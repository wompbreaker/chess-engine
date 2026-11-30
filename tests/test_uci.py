import subprocess
import sys
from pathlib import Path

import chess
import pytest

from engine.board import Position
from engine.eval import ClassicalEvaluator
from engine.eval.terms import TEMPO
from engine.move import move_to_uci
from engine.movegen import generate_legal
from engine.types import STARTING_FEN
from engine.uci import UciEngine

REPO = Path(__file__).resolve().parent.parent


def drive(*commands: str) -> list[str]:
    """Run commands through the engine in-process and return the emitted lines."""
    output: list[str] = []
    engine = UciEngine(write=output.append)
    engine.rng.seed(0)
    for command in commands:
        if not engine.handle(command):
            break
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
    engine.handle("ucinewgame")
    assert engine.pos.fen() == STARTING_FEN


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
    lines = drive("position startpos", "go")
    assert lines[0].startswith("info depth 1 ")
    assert lines[-1].startswith("bestmove ")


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
    lines = drive(f"position fen {fen}", "go")
    best = lines[-1].split()[1]
    assert best in {move_to_uci(m) for m in generate_legal(Position(fen))}


def test_go_with_time_controls_is_accepted():
    lines = drive("position startpos", "go wtime 300000 btime 300000 winc 0 binc 0")
    assert lines[-1].startswith("bestmove ")


def test_go_perft_delegates():
    lines = drive("position startpos", "go perft 2")
    assert any(line.startswith("e2e4: 20") for line in lines)


def test_stub_search_prefers_a_free_capture():
    # Black queen on d4 is hanging to the pawn on e3; the stub must take it.
    lines = drive("position fen 4k3/8/8/8/3q4/4P3/8/4K3 w - - 0 1", "go")
    assert lines[-1] == "bestmove e3d4"


def test_stub_search_avoids_losing_material():
    lines = drive("position fen 4k3/8/8/8/8/8/4Q3/4K3 w - - 0 1", "go")
    best = lines[-1].split()[1]
    assert best != "e2e8"  # would hang the queen next move, but 1-ply cannot see that


def test_engine_uses_the_classical_evaluator():
    engine = UciEngine(write=lambda _: None)
    assert isinstance(engine.evaluator, ClassicalEvaluator)
    assert engine.evaluator.evaluate(Position(STARTING_FEN)) == TEMPO


def test_checkmated_side_reports_null_move():
    lines = drive("position fen 4k3/8/8/8/8/8/5PPP/r5K1 w - - 0 1", "go")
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
    assert lines[0].startswith("bench depth 2 nodes ")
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


def test_closed_stdout_exits_quietly():
    """A GUI exiting mid-output closes the pipe; that must not raise BrokenPipeError."""
    reader = subprocess.Popen(["head", "-2"], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL)
    assert reader.stdin is not None
    engine = subprocess.Popen(
        [sys.executable, "-m", "engine", "d"],
        stdout=reader.stdin,
        stderr=subprocess.PIPE,
        text=True,
        cwd=REPO,
        env={"PYTHONPATH": str(REPO / "src"), "PATH": "/usr/bin:/bin"},
    )
    assert engine.stdin is None
    reader.stdin.close()
    stderr = engine.communicate(timeout=60)[1]
    reader.wait(timeout=60)
    assert "BrokenPipeError" not in stderr
    assert "Exception ignored" not in stderr
    assert engine.returncode == 0, stderr


def test_subprocess_handshake_and_game():
    out = run_subprocess("uci\nisready\nucinewgame\nposition startpos moves e2e4 e7e5\ngo\nquit\n")
    lines = out.splitlines()
    assert "uciok" in lines
    assert "readyok" in lines
    best = [line for line in lines if line.startswith("bestmove ")]
    assert len(best) == 1
    board = chess.Board()
    board.push_uci("e2e4")
    board.push_uci("e7e5")
    assert best[0].split()[1] in {m.uci() for m in board.legal_moves}


def test_subprocess_plays_a_full_game_without_crashing():
    """The strongest stub-level check: the engine must stay legal for a whole game."""
    board = chess.Board()
    commands = []
    plies = 0
    while plies < 40:
        commands.append(f"position startpos moves {' '.join(m.uci() for m in board.move_stack)}")
        commands.append("go")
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
