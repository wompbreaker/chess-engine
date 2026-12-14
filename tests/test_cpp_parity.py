"""The C++ engines, one per Python tag, checked against their Python originals.

Skipped unless ``CHESS_ENGINE_CPP_DIR`` names the directory holding the
``chess-engine-<version>`` binaries (``cpp/build/release/bin`` after ``make cpp-build``).
The tag comparison needs the git tags, which ``git archive`` reads from the repository.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import chess
import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))

import version_parity  # noqa: E402

ENGINE_DIR = os.environ.get("CHESS_ENGINE_CPP_DIR")

pytestmark = pytest.mark.skipif(
    not ENGINE_DIR, reason="set CHESS_ENGINE_CPP_DIR to test the C++ engines"
)


def binary(version: str) -> str:
    assert ENGINE_DIR is not None
    path = version_parity.cpp_binary(Path(ENGINE_DIR), version)
    if not path.exists():
        pytest.fail(f"missing {path}; build with `make cpp-build`")
    return str(path)


@pytest.fixture(scope="module")
def tag_cache():
    with tempfile.TemporaryDirectory(prefix="ce-tags-") as directory:
        yield Path(directory)


@pytest.mark.parametrize("version", version_parity.VERSIONS)
def test_matches_python_tag(version, tag_cache):
    assert ENGINE_DIR is not None
    report = version_parity.check_version(
        version, Path(ENGINE_DIR), tag_cache, version_parity.Settings()
    )
    assert report.ok, "\n".join(report.failures)


def run(version: str, stdin: str, timeout: float = 60.0) -> list[str]:
    result = subprocess.run(
        [binary(version)],
        input=stdin,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout.splitlines()


@pytest.mark.parametrize("version", version_parity.VERSIONS)
def test_full_protocol_exchange(version):
    lines = run(
        version,
        "uci\nisready\nucinewgame\nsetoption name Hash value 8\n"
        "position startpos moves e2e4 e7e5\ngo depth 3\nquit\n",
    )
    assert "uciok" in lines
    assert "readyok" in lines
    best = [line for line in lines if line.startswith("bestmove ")]
    assert len(best) == 1
    board = chess.Board()
    board.push_uci("e2e4")
    board.push_uci("e7e5")
    assert best[0].split()[1] in {move.uci() for move in board.legal_moves}


@pytest.mark.parametrize("version", version_parity.VERSIONS)
def test_stop_interrupts_infinite_search(version):
    process = subprocess.Popen(
        [binary(version)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1
    )
    assert process.stdin is not None
    assert process.stdout is not None
    try:
        process.stdin.write("position startpos\ngo infinite\n")
        process.stdin.flush()
        time.sleep(0.3)
        process.stdin.write("stop\n")
        process.stdin.flush()
        best = None
        deadline = time.perf_counter() + 30
        while time.perf_counter() < deadline:
            line = process.stdout.readline()
            if not line or line.startswith("bestmove "):
                best = line.strip()
                break
        assert best, "no bestmove after stop"
        assert best.split()[1] in {move.uci() for move in chess.Board().legal_moves}
        process.stdin.write("quit\n")
        process.stdin.flush()
        assert process.wait(timeout=30) == 0
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=10)


def is_bestmove(line: str) -> bool:
    return line.startswith("bestmove ")


@contextmanager
def live_engine(version: str) -> Iterator[version_parity.UciProcess]:
    """An engine whose stdin stays open, so only the commands sent can end a search.

    End of input counts as ``quit`` and stops any search at once, so a test that pipes
    all its input in one go cannot tell a working time limit from end of input.
    """
    engine = version_parity.UciProcess([binary(version)])
    try:
        # Wait out start-up so the timings below measure only the search.
        engine.send("isready")
        engine.read_until(lambda line: line == "readyok", timeout=30)
        yield engine
    finally:
        engine.close()


@pytest.mark.parametrize("version", ["v5", "v6", "v8.1"])
def test_movetime_is_honoured(version):
    with live_engine(version) as engine:
        engine.send("position startpos")
        start = time.perf_counter()
        engine.send("go movetime 300")
        best = engine.read_until(is_bestmove, timeout=30)[-1]
        elapsed = time.perf_counter() - start
    assert best.split()[1] in {move.uci() for move in chess.Board().legal_moves}
    # 300 ms less the 10 ms default Move Overhead: far above an immediate answer.
    assert 0.1 <= elapsed < 5.0, elapsed


@pytest.mark.parametrize("version", ["v7", "v8.1"])
def test_ponder_then_ponderhit_reports_a_move(version):
    board = chess.Board()
    board.push_uci("e2e4")
    with live_engine(version) as engine:
        engine.send("position startpos moves e2e4")
        engine.send("go ponder wtime 2000 btime 2000")
        # Pondering is on the opponent's clock: no move may come before ponderhit.
        with pytest.raises(TimeoutError):
            engine.read_until(is_bestmove, timeout=0.3)
        engine.send("ponderhit")
        best = engine.read_until(is_bestmove, timeout=30)[-1]
    assert best.split()[1] in {move.uci() for move in board.legal_moves}


@pytest.mark.skipif(sys.platform == "win32", reason="closing a pipe early is POSIX-specific")
@pytest.mark.parametrize("version", ["v3.5", "v8.1"])
def test_closed_stdout_exits_quietly(version):
    read_fd, write_fd = os.pipe()
    os.close(read_fd)
    with os.fdopen(write_fd, "wb") as write_pipe:
        engine = subprocess.run(
            [binary(version), "d"],
            stdout=write_pipe,
            stderr=subprocess.PIPE,
            text=True,
            timeout=60,
            check=False,
        )
    assert engine.stderr == ""
    assert engine.returncode == 0
