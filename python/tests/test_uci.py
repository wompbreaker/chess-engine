import errno
import os
import subprocess
import sys
import time
from pathlib import Path

import chess
import pytest

from engine import __main__ as engine_main
from engine.board import Position
from engine.eval import ClassicalEvaluator
from engine.eval.terms import TEMPO
from engine.move import move_to_uci
from engine.movegen import generate_legal
from engine.types import STARTING_FEN
from engine.uci import UciEngine, _stdout_operation

REPO = Path(__file__).resolve().parent.parent


def drive(*commands: str) -> list[str]:
    """Run commands through the engine in-process and return the emitted lines.

    The search runs on a worker thread, so each command is followed by a wait to keep
    these tests deterministic.
    """
    output: list[str] = []
    engine = UciEngine(write=output.append)
    for command in commands:
        if not engine.handle(command):
            break
        engine.wait_for_search()
    engine.stop_search()
    return output


# --- Handshake ------------------------------------------------------------


def test_uci_handshake():
    lines = drive("uci")
    assert lines[-1] == "uciok"
    assert any(line.startswith("id name ") for line in lines)
    assert any(line.startswith("id author ") for line in lines)
    assert any(line.startswith("option name Hash ") for line in lines)


def test_isready():
    assert drive("isready") == ["readyok"]


def test_quit_stops_processing():
    assert drive("quit", "isready") == []


def test_unknown_command_is_reported_not_fatal():
    lines = drive("frobnicate", "isready")
    assert lines[0].startswith("info string unknown command")
    assert lines[-1] == "readyok"


def test_blank_lines_ignored():
    assert drive("", "   ", "isready") == ["readyok"]


# --- position -------------------------------------------------------------


def test_position_startpos_with_moves():
    engine = UciEngine(write=lambda _: None)
    engine.handle("position startpos moves e2e4 e7e5 g1f3")
    board = chess.Board()
    for uci in ("e2e4", "e7e5", "g1f3"):
        board.push_uci(uci)
    assert engine.pos.fen() == board.fen()


def test_position_fen_with_moves():
    fen = "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1"
    engine = UciEngine(write=lambda _: None)
    engine.handle(f"position fen {fen} moves e1g1 h3g2")
    board = chess.Board(fen)
    board.push_uci("e1g1")
    board.push_uci("h3g2")
    assert engine.pos.fen() == board.fen()


def test_position_fen_without_moves():
    fen = "8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1"
    engine = UciEngine(write=lambda _: None)
    engine.handle(f"position fen {fen}")
    assert engine.pos.fen() == fen


def test_ucinewgame_resets():
    engine = UciEngine(write=lambda _: None)
    engine.handle("position startpos moves e2e4")
    engine.handle("setoption name Hash value 1")
    searcher = engine.searcher
    for key in range(1, 101):
        searcher.tt.store(key, 0, 1, 10, 0, 0)
    assert searcher.tt.hashfull() > 0
    searcher.ordering.history[0][0] = 1
    engine.handle("ucinewgame")
    assert engine.pos.fen() == STARTING_FEN
    assert engine.searcher is searcher
    assert searcher.tt.hashfull() == 0
    assert searcher.ordering.history[0][0] == 0


def test_hash_option_resizes_table_and_reports_usage():
    lines: list[str] = []
    engine = UciEngine(write=lines.append)
    engine.handle("setoption name Hash value 1")
    engine.handle("position startpos")
    engine.handle("go depth 1")
    engine.wait_for_search()
    assert any(" hashfull " in line for line in lines if line.startswith("info depth "))


def test_illegal_move_reported_without_crashing():
    output: list[str] = []
    engine = UciEngine(write=output.append)
    engine.handle("position startpos moves e2e5")
    assert any("illegal" in line for line in output)
    assert engine.handle("isready")


def test_malformed_fen_reported_without_crashing():
    output: list[str] = []
    engine = UciEngine(write=output.append)
    engine.handle("position fen not-a-fen w - - 0 1")
    assert any(line.startswith("info string") for line in output)


# --- go -------------------------------------------------------------------


def test_go_emits_info_then_bestmove():
    lines = drive("position startpos", "go depth 2")
    assert lines[0].startswith("info depth 1 ")
    assert lines[-1].startswith("bestmove ")


def test_go_reports_increasing_depths():
    lines = drive("position startpos", "go depth 3")
    depths = [int(line.split()[2]) for line in lines if line.startswith("info depth ")]
    assert depths == [1, 2, 3]


def test_bestmove_includes_ponder_when_the_pv_is_long_enough():
    lines = drive("position startpos", "go depth 3")
    assert " ponder " in lines[-1]


@pytest.mark.parametrize(
    "fen",
    [
        STARTING_FEN,
        "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1",
        "8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1",
        "4k3/8/8/8/8/8/8/4K2R w K - 0 1",
    ],
)
def test_bestmove_is_always_legal(fen):
    lines = drive(f"position fen {fen}", "go depth 2")
    best = lines[-1].split()[1]
    assert best in {move_to_uci(m) for m in generate_legal(Position(fen))}


def test_go_with_time_controls_is_accepted():
    lines = drive("position startpos", "go wtime 3000 btime 3000 winc 0 binc 0")
    assert lines[-1].startswith("bestmove ")


def test_go_movetime_is_respected():
    start = time.perf_counter()
    lines = drive("position startpos", "go movetime 200")
    assert time.perf_counter() - start < 3.0
    assert lines[-1].startswith("bestmove ")


def test_go_perft_delegates():
    lines = drive("position startpos", "go perft 2")
    assert any(line.startswith("e2e4: 20") for line in lines)


def test_search_prefers_a_free_capture():
    lines = drive("position fen 4k3/8/8/8/3q4/4P3/8/4K3 w - - 0 1", "go depth 2")
    assert lines[-1].startswith("bestmove e3d4")


def test_mate_is_reported_as_a_mate_score():
    lines = drive("position fen 6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1", "go depth 3")
    assert "score mate 1" in lines[-2]
    assert lines[-1].startswith("bestmove a1a8")


def test_engine_uses_the_classical_evaluator():
    engine = UciEngine(write=lambda _: None)
    assert isinstance(engine.evaluator, ClassicalEvaluator)
    assert engine.evaluator.evaluate(Position(STARTING_FEN)) == TEMPO


def test_checkmated_side_reports_null_move():
    lines = drive("position fen 4k3/8/8/8/8/8/5PPP/r5K1 w - - 0 1", "go depth 2")
    assert lines[-1] == "bestmove 0000"


# --- Debug commands -------------------------------------------------------


def test_display_command():
    lines = drive("position startpos", "d")
    assert any(line.startswith("8 r n b q k b n r") for line in lines)
    assert any(line.startswith("legal moves (20)") for line in lines)
    assert any(line == "in check: False" for line in lines)


def test_perft_command_matches_known_counts():
    lines = drive("position startpos", "perft 3")
    assert any(line.startswith("nodes 8902 ") for line in lines)


def test_eval_command():
    lines = drive("position startpos", "eval")
    assert lines[-1] == f"score {TEMPO} cp (side to move)"


def test_bench_command():
    lines = drive("bench 2")
    assert lines[-2].startswith("bench depth 2 nodes ")
    assert lines[-1].startswith("nps ")


# --- End-to-end over a pipe ----------------------------------------------


def run_subprocess(stdin: str) -> str:
    env_src = str(REPO / "src")
    result = subprocess.run(
        [sys.executable, "-m", "engine"],
        check=False,
        input=stdin,
        capture_output=True,
        text=True,
        timeout=60,
        cwd=REPO,
        env={"PYTHONPATH": env_src, "PATH": "/usr/bin:/bin"},
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


@pytest.mark.parametrize(("args", "stdin"), [(["d"], ""), ([], "d\n")])
def test_closed_stdout_exits_quietly(args, stdin):
    """A GUI closing its output pipe must not produce an error."""
    read_fd, write_fd = os.pipe()
    os.close(read_fd)
    with os.fdopen(write_fd, "wb") as write_pipe:
        engine = subprocess.run(
            [sys.executable, "-m", "engine", *args],
            input=stdin,
            stdout=write_pipe,
            stderr=subprocess.PIPE,
            text=True,
            timeout=60,
            cwd=REPO,
            env={**os.environ, "PYTHONPATH": str(REPO / "src")},
            check=False,
        )
    assert engine.stderr == ""
    assert engine.returncode == 0, engine.stderr


@pytest.mark.parametrize(
    ("platform", "error_number", "expected"),
    [
        ("win32", errno.EINVAL, BrokenPipeError),
        ("linux", errno.EINVAL, OSError),
        ("win32", errno.EACCES, PermissionError),
    ],
)
def test_stdout_operation_handles_only_windows_invalid_argument(
    monkeypatch, platform, error_number, expected
):
    monkeypatch.setattr(sys, "platform", platform)

    def fail():
        raise OSError(error_number, "test error")

    with pytest.raises(expected) as exc_info:
        _stdout_operation(fail)
    assert type(exc_info.value) is expected


@pytest.mark.parametrize("fail_during_output", [True, False])
def test_run_handles_windows_stdout_error(monkeypatch, fail_during_output):
    class FailedStdout:
        def write(self, text):
            raise OSError(errno.EINVAL, "closed pipe")

        def flush(self):
            raise OSError(errno.EINVAL, "closed pipe")

        def fileno(self):
            return 1

    redirected = []
    with monkeypatch.context() as patch:
        patch.setattr(sys, "platform", "win32")
        patch.setattr(sys, "stdout", FailedStdout())
        patch.setattr(os, "dup2", lambda source, target: redirected.append(target))
        if fail_during_output:
            patch.setattr(sys, "argv", ["engine", "d"])
        else:
            patch.setattr(engine_main, "main", lambda: 0)
        assert engine_main.run() == 0
    assert redirected == [1]


def test_run_does_not_hide_unrelated_windows_errors(monkeypatch):
    def fail():
        raise OSError(errno.EINVAL, "unrelated error")

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(engine_main, "main", fail)
    with pytest.raises(OSError, match="unrelated error"):
        engine_main.run()


def test_subprocess_handshake_and_game():
    out = run_subprocess(
        "uci\nisready\nucinewgame\nposition startpos moves e2e4 e7e5\ngo depth 2\nquit\n"
    )
    lines = out.splitlines()
    assert "uciok" in lines
    assert "readyok" in lines
    best = [line for line in lines if line.startswith("bestmove ")]
    assert len(best) == 1
    board = chess.Board()
    board.push_uci("e2e4")
    board.push_uci("e7e5")
    assert best[0].split()[1] in {m.uci() for m in board.legal_moves}


@pytest.mark.slow
def test_subprocess_plays_a_full_game_without_crashing():
    """The engine must stay legal across a whole game driven over a real pipe."""
    board = chess.Board()
    commands = []
    plies = 0
    while plies < 30:
        commands.append(f"position startpos moves {' '.join(m.uci() for m in board.move_stack)}")
        commands.append("go depth 2")
        out = run_subprocess("\n".join([*commands, "quit"]) + "\n")
        best = [line for line in out.splitlines() if line.startswith("bestmove ")][-1]
        uci = best.split()[1]
        if uci == "0000":
            break
        assert uci in {m.uci() for m in board.legal_moves}, board.fen()
        board.push_uci(uci)
        plies += 1
        if board.is_game_over():
            break
    assert plies > 0
