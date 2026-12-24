"""Concurrency and protocol tests for the threaded UCI layer.

The point of running the search on a worker thread is that the main thread stays
responsive, so these tests are mostly about *timing*: commands sent during a search must
be answered while the search is still running, and a search must stop promptly when told
to.

Subprocess tests drive a real engine process over pipes, which is the only way to catch
buffering and shutdown problems that in-process tests cannot see.
"""

import subprocess
import sys
import threading
import time
from pathlib import Path

import chess
import pytest

from engine.board import Position
from engine.move import move_to_uci
from engine.movegen import generate_legal
from engine.search import SearchLimits
from engine.types import STARTING_FEN
from engine.uci import UciEngine

REPO = Path(__file__).resolve().parent.parent


class Recorder:
    """Thread-safe capture of engine output."""

    def __init__(self) -> None:
        self.lines: list[str] = []
        self._lock = threading.Lock()

    def __call__(self, text: str) -> None:
        with self._lock:
            self.lines.append(text)

    def snapshot(self) -> list[str]:
        with self._lock:
            return list(self.lines)

    def wait_for(self, prefix: str, timeout: float = 30.0) -> str:
        deadline = time.perf_counter() + timeout
        while time.perf_counter() < deadline:
            for line in self.snapshot():
                if line.startswith(prefix):
                    return line
            time.sleep(0.005)
        raise AssertionError(f"no line starting with {prefix!r}; got {self.snapshot()}")


@pytest.fixture
def engine():
    recorder = Recorder()
    instance = UciEngine(write=recorder)
    instance.out = recorder  # type: ignore[attr-defined]
    yield instance
    instance.stop_search()


# --- The search must not block the main thread ----------------------------


def test_go_returns_immediately(engine):
    engine.handle("position startpos")
    start = time.perf_counter()
    engine.handle("go infinite")
    assert time.perf_counter() - start < 0.5
    assert engine.searching
    engine.stop_search()


def test_isready_is_answered_during_a_search(engine):
    engine.handle("position startpos")
    engine.handle("go infinite")
    start = time.perf_counter()
    engine.handle("isready")
    elapsed = time.perf_counter() - start
    assert elapsed < 0.5
    assert "readyok" in engine.out.snapshot()
    assert engine.searching  # still going; isready did not wait for it
    engine.stop_search()


def test_stop_ends_an_infinite_search(engine):
    engine.handle("position startpos")
    engine.handle("go infinite")
    time.sleep(0.2)
    start = time.perf_counter()
    engine.handle("stop")
    assert time.perf_counter() - start < 10.0
    assert not engine.searching
    assert engine.out.wait_for("bestmove ")


def test_stop_without_a_search_is_harmless(engine):
    engine.handle("stop")
    engine.handle("isready")
    assert "readyok" in engine.out.snapshot()


def test_infinite_search_reports_a_legal_move_after_stop(engine):
    engine.handle("position startpos")
    engine.handle("go infinite")
    time.sleep(0.3)
    engine.handle("stop")
    best = engine.out.wait_for("bestmove ").split()[1]
    assert best in {move_to_uci(m) for m in generate_legal(Position(STARTING_FEN))}


def test_a_new_go_stops_the_previous_search(engine):
    engine.handle("position startpos")
    engine.handle("go infinite")
    time.sleep(0.1)
    engine.handle("go depth 2")
    engine.wait_for_search()
    assert len([line for line in engine.out.snapshot() if line.startswith("bestmove ")]) == 2


def test_position_during_a_search_does_not_corrupt_it(engine):
    """The search holds a copy, so changing the board mid-search is safe."""
    engine.handle("position startpos")
    engine.handle("go infinite")
    time.sleep(0.2)
    engine.handle("position fen 4k3/8/8/8/8/8/8/4K2R w K - 0 1")
    engine.wait_for_search()
    best = engine.out.wait_for("bestmove ").split()[1]
    # The reported move belongs to the position the search started from.
    assert best in {move_to_uci(m) for m in generate_legal(Position(STARTING_FEN))}


def test_quit_during_a_search_stops_it(engine):
    engine.handle("position startpos")
    engine.handle("go infinite")
    time.sleep(0.1)
    assert engine.handle("quit") is False
    assert not engine.searching


def _delay_search_start(engine, monkeypatch):
    """Widen the window between starting the worker and the search beginning."""
    original = engine.searcher.search

    def delayed(*args, **kwargs):
        time.sleep(0.05)
        return original(*args, **kwargs)

    monkeypatch.setattr(engine.searcher, "search", delayed)


def test_immediate_stop_is_never_lost(engine, monkeypatch):
    """A stop sent before the worker has started searching must still end it."""
    _delay_search_start(engine, monkeypatch)
    engine.handle("position startpos")
    workers = []
    for _ in range(5):
        engine.handle("go infinite")
        workers.append(engine._thread)
        engine.handle("stop")
        assert not engine.searching
    bestmoves = [line for line in engine.out.snapshot() if line.startswith("bestmove ")]
    assert len(bestmoves) == 5
    assert not any(worker.is_alive() for worker in workers)


def test_immediate_go_after_go_leaves_no_worker_behind(engine, monkeypatch):
    _delay_search_start(engine, monkeypatch)
    engine.handle("position startpos")
    engine.handle("go infinite")
    first = engine._thread
    engine.handle("go depth 1")
    engine.wait_for_search()
    assert len([line for line in engine.out.snapshot() if line.startswith("bestmove ")]) == 2
    assert not first.is_alive()


@pytest.mark.parametrize(
    ("fen", "expected"),
    [
        ("6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1", "bestmove a1a8"),  # mate in one
        ("7k/5Q2/6K1/8/8/8/8/8 b - - 0 1", "bestmove 0000"),  # stalemate
    ],
    ids=["mate", "stalemate"],
)
def test_infinite_search_waits_for_stop_even_when_finished(engine, fen, expected):
    """UCI forbids `bestmove` during `go infinite` until `stop`, however early it's done."""
    engine.handle(f"position fen {fen}")
    engine.handle("go infinite")
    time.sleep(0.3)
    assert not any(line.startswith("bestmove ") for line in engine.out.snapshot())
    engine.handle("stop")
    assert engine.out.wait_for("bestmove ").startswith(expected)


# --- Pondering ------------------------------------------------------------


def test_ponder_does_not_report_a_move_until_told(engine):
    engine.handle("position startpos")
    engine.handle("go ponder depth 2")
    time.sleep(0.5)
    assert not any(line.startswith("bestmove ") for line in engine.out.snapshot())
    engine.handle("stop")
    assert engine.out.wait_for("bestmove ")


def test_ponderhit_releases_the_move(engine):
    engine.handle("position startpos")
    engine.handle("go ponder depth 2")
    time.sleep(0.3)
    engine.handle("ponderhit")
    assert engine.out.wait_for("bestmove ")


def test_immediate_ponderhit_is_never_lost(engine, monkeypatch):
    """A ponderhit sent before the worker starts must still switch to the real clock."""
    _delay_search_start(engine, monkeypatch)
    engine.handle("position startpos")
    engine.handle("go ponder wtime 2000 btime 2000")
    engine.handle("ponderhit")
    assert engine.out.wait_for("bestmove ", timeout=5.0)


def test_ponderhit_switches_to_the_real_clock(engine):
    engine.handle("position startpos")
    engine.handle("go ponder wtime 1000 btime 1000")
    time.sleep(0.2)
    start = time.perf_counter()
    engine.handle("ponderhit")
    engine.out.wait_for("bestmove ")
    assert time.perf_counter() - start < 10.0


def test_ponder_is_parsed_separately_from_infinite():
    limits = SearchLimits.parse(["ponder", "wtime", "60000", "btime", "60000"])
    assert limits.ponder
    assert not limits.infinite
    assert limits.wtime == 60000  # clock info must survive, for use after ponderhit


def test_ponderhit_without_a_search_is_harmless(engine):
    engine.handle("ponderhit")
    engine.handle("isready")
    assert "readyok" in engine.out.snapshot()


# --- searchmoves ----------------------------------------------------------


def test_searchmoves_restricts_the_root(engine):
    engine.handle("position startpos")
    engine.handle("go depth 3 searchmoves a2a3")
    engine.wait_for_search()
    assert engine.out.wait_for("bestmove ").startswith("bestmove a2a3")


def test_searchmoves_parsing_stops_at_the_next_keyword():
    limits = SearchLimits.parse(["searchmoves", "e2e4", "d2d4", "depth", "5"])
    assert limits.searchmoves_uci == ["e2e4", "d2d4"]
    assert limits.depth == 5


def test_unknown_searchmoves_are_reported(engine):
    engine.handle("position startpos")
    engine.handle("go depth 2 searchmoves e2e5")
    engine.wait_for_search()
    assert any("ignoring unknown searchmove" in line for line in engine.out.snapshot())


# --- Options --------------------------------------------------------------


def test_declared_options():
    output: list[str] = []
    UciEngine(write=output.append).handle("uci")
    declared = {line for line in output if line.startswith("option name ")}
    names = {line.split("option name ")[1].split(" type")[0] for line in declared}
    assert names == {"Hash", "Threads", "Move Overhead", "Ponder", "Clear Hash"}


def test_hash_option_resizes_the_table(engine):
    engine.handle("setoption name Hash value 4")
    assert engine.hash_mb == 4
    engine.handle("position startpos")
    engine.handle("go depth 2")
    engine.wait_for_search()
    assert engine.out.wait_for("bestmove ")


def test_move_overhead_option(engine):
    engine.handle("setoption name Move Overhead value 250")
    assert engine.move_overhead == 250


def test_ponder_option(engine):
    engine.handle("setoption name Ponder value true")
    assert engine.ponder_enabled
    engine.handle("setoption name Ponder value false")
    assert not engine.ponder_enabled


def test_clear_hash_button_takes_no_value(engine):
    engine.handle("position startpos")
    engine.handle("go depth 3")
    engine.wait_for_search()
    engine.handle("setoption name Clear Hash")
    assert engine.searcher.tt.hashfull() == 0


@pytest.mark.parametrize("option", ["Hash value 1", "Clear Hash"])
def test_table_options_during_a_search_stop_it_safely(engine, option):
    engine.handle("position startpos")
    engine.handle("go infinite")
    time.sleep(0.05)
    engine.handle(f"setoption name {option}")
    assert not engine.searching
    lines = engine.out.snapshot()
    assert not any("search failed" in line for line in lines)
    best = engine.out.wait_for("bestmove ").split()[1]
    assert best in {move_to_uci(m) for m in generate_legal(Position(STARTING_FEN))}
    assert engine.searcher.tt.hashfull() == 0


def test_threads_above_one_is_reported(engine):
    engine.handle("setoption name Threads value 4")
    assert any("only one search thread" in line for line in engine.out.snapshot())


def test_eval_is_refused_during_a_search(engine):
    """The worker owns the evaluator's incremental state while it searches."""
    engine.handle("position startpos")
    engine.handle("go infinite")
    engine.handle("eval")
    assert "info string eval unavailable during search" in engine.out.snapshot()
    engine.handle("stop")
    engine.handle("eval")
    assert any(line.startswith("score ") for line in engine.out.snapshot())


def test_unknown_option_is_ignored(engine):
    engine.handle("setoption name Nonsense value 7")
    engine.handle("isready")
    assert "readyok" in engine.out.snapshot()


# --- info output ----------------------------------------------------------


def test_info_lines_carry_the_expected_fields(engine):
    engine.handle("position startpos")
    engine.handle("go depth 3")
    engine.wait_for_search()
    info = engine.out.wait_for("info depth 3")
    for field in ("seldepth", "score", "nodes", "nps", "hashfull", "time", "pv"):
        assert f" {field} " in info


def test_ucinewgame_clears_search_state(engine):
    engine.handle("position startpos")
    engine.handle("go depth 3")
    engine.wait_for_search()
    engine.handle("ucinewgame")
    assert engine.searcher.tt.hashfull() == 0
    assert engine.pos.fen() == STARTING_FEN


# --- Over a real pipe -----------------------------------------------------


def run_engine(stdin: str, timeout: float = 60.0) -> str:
    result = subprocess.run(
        [sys.executable, "-m", "engine"],
        input=stdin,
        capture_output=True,
        text=True,
        timeout=timeout,
        cwd=REPO,
        env={"PYTHONPATH": str(REPO / "src"), "PATH": "/usr/bin:/bin"},
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


def test_subprocess_stop_interrupts_an_infinite_search():
    """An infinite search must still terminate when `stop` arrives over the pipe."""
    process = subprocess.Popen(
        [sys.executable, "-m", "engine"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        bufsize=1,
        cwd=REPO,
        env={"PYTHONPATH": str(REPO / "src"), "PATH": "/usr/bin:/bin"},
    )
    assert process.stdin is not None
    assert process.stdout is not None
    try:
        process.stdin.write("position startpos\ngo infinite\n")
        process.stdin.flush()
        time.sleep(1.0)
        process.stdin.write("stop\n")
        process.stdin.flush()

        deadline = time.perf_counter() + 30
        best = None
        while time.perf_counter() < deadline:
            line = process.stdout.readline()
            if not line:
                break
            if line.startswith("bestmove "):
                best = line.strip()
                break
        assert best is not None, "engine never reported a move after stop"
        assert best.split()[1] in {move_to_uci(m) for m in generate_legal(Position(STARTING_FEN))}

        process.stdin.write("quit\n")
        process.stdin.flush()
        process.wait(timeout=30)
    finally:
        if process.poll() is None:
            process.kill()
        process.wait(timeout=10)


def test_subprocess_quit_during_infinite_search_exits():
    """`quit` mid-search must not hang the process."""
    process = subprocess.Popen(
        [sys.executable, "-m", "engine"],
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        text=True,
        cwd=REPO,
        env={"PYTHONPATH": str(REPO / "src"), "PATH": "/usr/bin:/bin"},
    )
    assert process.stdin is not None
    try:
        process.stdin.write("position startpos\ngo infinite\n")
        process.stdin.flush()
        time.sleep(0.5)
        process.stdin.write("quit\n")
        process.stdin.flush()
        assert process.wait(timeout=30) == 0
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=10)


def test_subprocess_full_protocol_exchange():
    out = run_engine(
        "uci\nisready\nucinewgame\nsetoption name Hash value 8\n"
        "position startpos moves e2e4 e7e5\ngo depth 3\nquit\n"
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


def test_subprocess_movetime_is_honoured():
    start = time.perf_counter()
    out = run_engine("position startpos\ngo movetime 500\nquit\n")
    elapsed = time.perf_counter() - start
    assert any(line.startswith("bestmove ") for line in out.splitlines())
    assert elapsed < 20.0
