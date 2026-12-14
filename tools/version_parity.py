#!/usr/bin/env python3
"""Check each C++ engine version against its own Python tag.

Every tag from v3.5 to v8.1 is a playable Python engine, and ``cpp/`` builds one C++
binary per tag. This script extracts each tag's Python source with ``git archive``, runs
both engines over UCI side by side, and compares their output:

* ``perft`` divides on the positions in ``data/perft_*.epd`` (every version)
* ``d`` and ``eval`` along seeded random games (every version)
* ``bench`` per-position node counts and best moves (every version)
* ``go depth N`` on bench, mate-suite and random-game positions: every ``info`` line
  apart from timing, plus ``bestmove`` (v5 onwards, with TT and history carried over
  between searches exactly as in a game)
* ``go nodes N``, whose limit is exact from v8.1
* positions whose history matters: a repetition, a halfmove clock of 97-99 and a game
  of 200+ plies sent as one move list (``d``, then ``eval`` or ``go depth N``)
* ``go depth N searchmoves ...`` (v7 onwards) and ``go depth N`` after
  ``setoption name Hash value 1`` (v5 onwards)
* the one-ply versions (v3.5, v4) choose randomly among tied moves, so for those the
  reported score and node count must match and the move must be one of the tied best

    python3 tools/version_parity.py                        # all versions, quick
    python3 tools/version_parity.py --versions v5 v8.1 --full
    python3 tools/version_parity.py --engine-dir path/to/bin
"""

from __future__ import annotations

import argparse
import io
import json
import os
import queue
import random
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from engine.board import Position  # noqa: E402
from engine.move import move_to_uci  # noqa: E402
from engine.movegen import generate_legal  # noqa: E402

VERSIONS = ("v3.5", "v4", "v5", "v6", "v7", "v8", "v8.1")
ONE_PLY = frozenset({"v3.5", "v4"})
FULL_UCI = frozenset({"v7", "v8", "v8.1"})  # searchmoves, ponder, the full option set
DEFAULT_ENGINE_DIR = ROOT / "cpp" / "build" / "release" / "bin"
BENCH_POSITIONS = (
    "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
    "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1",
    "8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1",
    "r4rk1/1pp1qppp/p1np1n2/2b1p1B1/2B1P1b1/P1NP1N2/1PP1QPPP/R4RK1 w - - 0 10",
)
TIMEOUT = 600.0
# Positions whose history changes the search: repetition and the fifty-move rule.
HISTORY_SETUPS = (
    # The start position twice already: the search can claim a draw by repeating.
    "position startpos moves g1f3 g8f6 f3g1 f6g8 g1f3",
    # The start position for the third time.
    "position startpos moves g1f3 g8f6 f3g1 f6g8 g1f3 g8f6 f3g1 f6g8",
    "position fen 8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 97 60",
    "position fen 8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 98 60",
    "position fen 8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 99 60",
    "position fen r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 99 60",
)
# (fen, searchmoves) for ``go depth N searchmoves ...``.
SEARCHMOVES_CASES = (
    ("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1", "a2a3 b1a3 h2h4"),
    ("r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1", "e1g1 d5e6 a2a4"),
    ("r4rk1/1pp1qppp/p1np1n2/2b1p1B1/2B1P1b1/P1NP1N2/1PP1QPPP/R4RK1 w - - 0 10", "g5f6"),
)
LONG_GAME_PLIES = 200


@dataclass
class Settings:
    """How much work each check does."""

    perft_max_nodes: int = 20_000
    games: int = 4
    game_plies: int = 60
    go_depth: int = 3
    go_positions: int = 12
    bench_depth: int = 3
    nodes_limit: int = 3_000

    @classmethod
    def full(cls) -> Settings:
        return cls(
            perft_max_nodes=200_000,
            games=12,
            game_plies=100,
            go_depth=4,
            go_positions=40,
            bench_depth=4,
            nodes_limit=20_000,
        )


@dataclass
class Report:
    version: str
    checks: dict[str, int] = field(default_factory=dict)
    failures: list[str] = field(default_factory=list)

    def record(self, name: str, mismatches: list[str]) -> None:
        self.checks[name] = self.checks.get(name, 0) + 1
        self.failures.extend(f"{name}: {message}" for message in mismatches)

    @property
    def ok(self) -> bool:
        return not self.failures


# --- Engines ------------------------------------------------------------------------------


class UciProcess:
    """A UCI engine on pipes, read by a background thread so reads can time out."""

    def __init__(self, command: list[str], env: dict[str, str] | None = None) -> None:
        self.command = command
        self.process = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            bufsize=1,
            env=env,
        )
        self._lines: queue.Queue[str | None] = queue.Queue()
        self._reader = threading.Thread(target=self._read, daemon=True)
        self._reader.start()

    def _read(self) -> None:
        assert self.process.stdout is not None
        for line in self.process.stdout:
            self._lines.put(line.rstrip("\r\n"))
        self._lines.put(None)

    def send(self, line: str) -> None:
        assert self.process.stdin is not None
        self.process.stdin.write(line + "\n")
        self.process.stdin.flush()

    def read_until(self, done: Callable[[str], bool], timeout: float = TIMEOUT) -> list[str]:
        lines: list[str] = []
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(f"{self.command[0]}: no reply; got {lines[-5:]}")
            try:
                line = self._lines.get(timeout=remaining)
            except queue.Empty:
                continue
            if line is None:
                raise RuntimeError(f"{self.command[0]} exited; got {lines[-5:]}")
            lines.append(line)
            if done(line):
                return lines

    def ask(self, command: str, done: Callable[[str], bool]) -> list[str]:
        self.send(command)
        return self.read_until(done)

    def close(self) -> None:
        try:
            self.send("quit")
            self.process.wait(timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            self.process.kill()


def extract_tag(tag: str, cache: Path) -> Path:
    """The ``src`` directory of ``tag``, extracted once into ``cache``."""
    target = cache / tag
    if not (target / "src" / "engine").is_dir():
        archive = subprocess.run(
            ["git", "archive", "--format=tar", tag, "src"],
            cwd=ROOT,
            check=True,
            capture_output=True,
        ).stdout
        with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
            tar.extractall(target, filter="data")
    return target / "src"


def python_engine(src: Path) -> UciProcess:
    env = {**os.environ, "PYTHONPATH": str(src), "PYTHONIOENCODING": "utf-8"}
    return UciProcess([sys.executable, "-u", "-m", "engine"], env=env)


def cpp_binary(engine_dir: Path, version: str) -> Path:
    name = f"chess-engine-{version}" + (".exe" if sys.platform == "win32" else "")
    return engine_dir / name


# --- Inputs ---------------------------------------------------------------------------------


def perft_cases(max_nodes: int) -> list[tuple[str, int]]:
    """(fen, depth) for the deepest depth of each EPD position within ``max_nodes``."""
    cases = []
    for name in ("perft_standard.epd", "perft_edge_cases.epd"):
        for raw in (ROOT / "data" / name).read_text().splitlines():
            line = raw.split("#", 1)[0].strip()
            if ";" not in line:
                continue
            fen, *fields = (part.strip() for part in line.split(";"))
            depths = [
                int(field.split()[0][1:])
                for field in fields
                if field.startswith("D") and int(field.split()[1]) <= max_nodes
            ]
            if depths:
                cases.append((fen, max(depths)))
    return cases


def random_games(count: int, plies: int, seed: int = 2026) -> list[list[str]]:
    """Seeded random games as UCI move lists, generated by the Python engine."""
    rng = random.Random(seed)
    games = []
    for _ in range(count):
        pos = Position()
        moves: list[str] = []
        for _ in range(plies):
            legal = generate_legal(pos)
            if not legal:
                break
            move = rng.choice(legal)
            moves.append(move_to_uci(move))
            pos.make_move(move)
        games.append(moves)
    return games


def long_game(min_plies: int = LONG_GAME_PLIES) -> list[str]:
    """The first seeded random game that lasts at least ``min_plies`` plies."""
    for seed in range(100):
        moves = random_games(1, min_plies + 20, seed=seed)[0]
        if len(moves) >= min_plies:
            return moves
    raise RuntimeError(f"no random game reached {min_plies} plies")


def game_positions(games: list[list[str]], every: int = 7) -> list[str]:
    fens = []
    for moves in games:
        pos = Position()
        for index, uci in enumerate(moves, start=1):
            pos.make_move(next(m for m in generate_legal(pos) if move_to_uci(m) == uci))
            if index % every == 0 and generate_legal(pos):
                fens.append(pos.fen())
    return fens


def mate_positions() -> list[str]:
    fens = []
    for raw in (ROOT / "data" / "mates.epd").read_text().splitlines():
        line = raw.strip()
        if line and not line.startswith("#"):
            fens.append(" ".join(line.split()[:6]))
    return fens


def go_positions(settings: Settings, games: list[list[str]]) -> list[str]:
    candidates = list(BENCH_POSITIONS) + mate_positions()[:8] + game_positions(games)
    return candidates[: settings.go_positions]


# --- Normalisation ----------------------------------------------------------------------------


def without_timing(line: str) -> str:
    """Drop the fields that legitimately differ between runs: nps and time."""
    tokens = line.split()
    kept = []
    skip = False
    for token in tokens:
        if skip:
            skip = False
            continue
        if token in ("nps", "time"):
            skip = True
            continue
        kept.append(token)
    return " ".join(kept)


def diff(label: str, expected: list[str], actual: list[str]) -> list[str]:
    if expected == actual:
        return []
    for index, (want, got) in enumerate(zip(expected, actual, strict=False)):
        if want != got:
            return [f"{label}: line {index}: python {want!r} != c++ {got!r}"]
    return [f"{label}: python has {len(expected)} lines, c++ has {len(actual)}"]


# --- Checks ---------------------------------------------------------------------------------


def check_perft(py: UciProcess, cpp: UciProcess, cases: Iterable[tuple[str, int]]) -> list[str]:
    def run(engine: UciProcess, fen: str, depth: int) -> list[str]:
        engine.send(f"position fen {fen}")
        lines = engine.ask(f"perft {depth}", lambda line: line.startswith("nodes "))
        return [*lines[:-1], lines[-1].split(" time ")[0]]

    problems = []
    for fen, depth in cases:
        problems += diff(f"perft {depth} {fen}", run(py, fen, depth), run(cpp, fen, depth))
    return problems


def check_display_and_eval(py: UciProcess, cpp: UciProcess, games: list[list[str]]) -> list[str]:
    def run(engine: UciProcess, moves: list[str]) -> list[str]:
        engine.send("position startpos moves " + " ".join(moves) if moves else "position startpos")
        lines = engine.ask("d", lambda line: line.startswith("in check:"))
        return lines + engine.ask("eval", lambda line: " cp " in line or "info string" in line)

    problems = []
    for moves in games:
        for ply in range(0, len(moves) + 1, 3):
            prefix = moves[:ply]
            problems += diff(f"d/eval after {' '.join(prefix)}", run(py, prefix), run(cpp, prefix))
            if problems:
                return problems
    return problems


def check_bench(py: UciProcess, cpp: UciProcess, depth: int) -> list[str]:
    def run(engine: UciProcess) -> list[str]:
        lines = engine.ask(f"bench {depth}", lambda line: line.startswith("nps "))
        return [line.split(" time ")[0] for line in lines[:-1]]

    return diff(f"bench {depth}", run(py), run(cpp))


def check_go(py: UciProcess, cpp: UciProcess, fens: list[str], command: str) -> list[str]:
    def run(engine: UciProcess, fen: str) -> list[str]:
        engine.send(f"position fen {fen}")
        lines = engine.ask(command, lambda line: line.startswith("bestmove"))
        return [without_timing(line) for line in lines]

    for engine in (py, cpp):
        engine.send("ucinewgame")
    problems = []
    for fen in fens:
        problems += diff(f"{command} {fen}", run(py, fen), run(cpp, fen))
    return problems


def check_history(py: UciProcess, cpp: UciProcess, version: str, depth: int) -> list[str]:
    """Repetitions, a fifty-move clock near 100, and a long game as one move list."""

    def run(engine: UciProcess, setup: str) -> list[str]:
        engine.send(setup)
        lines = engine.ask("d", lambda line: line.startswith("in check:"))
        if version in ONE_PLY:
            # The move is a random pick among ties; eval is the deterministic part.
            return lines + engine.ask("eval", lambda line: " cp " in line or "info string" in line)
        searched = engine.ask(f"go depth {depth}", lambda line: line.startswith("bestmove"))
        return lines + [without_timing(line) for line in searched]

    for engine in (py, cpp):
        engine.send("ucinewgame")
    setups = [*HISTORY_SETUPS, "position startpos moves " + " ".join(long_game())]
    problems = []
    for setup in setups:
        problems += diff(setup[:80], run(py, setup), run(cpp, setup))
    return problems


def check_searchmoves(py: UciProcess, cpp: UciProcess, depth: int) -> list[str]:
    problems = []
    for fen, moves in SEARCHMOVES_CASES:
        problems += check_go(py, cpp, [fen], f"go depth {depth} searchmoves {moves}")
    return problems


_TIED_SCRIPT = r"""
import json, sys
from engine.board import Position
from engine.move import move_to_uci
from engine.movegen import generate_legal
if sys.argv[1] == "material":
    from engine.uci import material_balance as score_of
else:
    from engine.eval import ClassicalEvaluator
    score_of = ClassicalEvaluator().evaluate
results = []
for fen in json.load(sys.stdin):
    pos = Position(fen)
    moves = generate_legal(pos)
    best, tied = -(10**9), []
    for move in moves:
        pos.make_move(move)
        score = -score_of(pos)
        pos.unmake_move()
        if score > best:
            best, tied = score, [move_to_uci(move)]
        elif score == best:
            tied.append(move_to_uci(move))
    results.append({"score": best if moves else 0, "nodes": len(moves), "tied": tied or ["0000"]})
print(json.dumps(results))
"""


def check_one_ply(src: Path, cpp: UciProcess, version: str, fens: list[str]) -> list[str]:
    """v3.5 and v4 pick uniformly among tied moves, so compare against the whole tie set."""
    env = {**os.environ, "PYTHONPATH": str(src)}
    mode = "material" if version == "v3.5" else "classical"
    reference = json.loads(
        subprocess.run(
            [sys.executable, "-c", _TIED_SCRIPT, mode],
            input=json.dumps(fens),
            env=env,
            capture_output=True,
            text=True,
            check=True,
        ).stdout
    )
    problems = []
    for fen, expected in zip(fens, reference, strict=True):
        cpp.send(f"position fen {fen}")
        info, best = cpp.ask("go", lambda line: line.startswith("bestmove"))[-2:]
        tokens = info.split()
        score = int(tokens[tokens.index("cp") + 1])
        nodes = int(tokens[tokens.index("nodes") + 1])
        move = best.split()[1]
        if (score, nodes) != (expected["score"], expected["nodes"]):
            problems.append(f"{fen}: c++ score/nodes {score}/{nodes}, python {expected}")
        if move not in expected["tied"]:
            problems.append(f"{fen}: c++ played {move}, not one of {expected['tied']}")
    return problems


def check_version(version: str, engine_dir: Path, cache: Path, settings: Settings) -> Report:
    report = Report(version)
    binary = cpp_binary(engine_dir, version)
    if not binary.exists():
        report.failures.append(f"missing binary {binary}")
        return report

    src = extract_tag(version, cache)
    games = random_games(settings.games, settings.game_plies)
    fens = go_positions(settings, games)
    py = python_engine(src)
    cpp = UciProcess([str(binary)])
    try:
        report.record("perft", check_perft(py, cpp, perft_cases(settings.perft_max_nodes)))
        report.record("d+eval", check_display_and_eval(py, cpp, games))
        bench_depth = settings.bench_depth if version not in ONE_PLY else 3
        report.record("bench", check_bench(py, cpp, bench_depth))
        if version in ONE_PLY:
            report.record("go (one ply)", check_one_ply(src, cpp, version, fens))
        else:
            report.record("go depth", check_go(py, cpp, fens, f"go depth {settings.go_depth}"))
        if version == "v8.1":
            # Node limits are only exact from v8.1; earlier tags checked every 2048 nodes.
            report.record(
                "go nodes", check_go(py, cpp, fens[:6], f"go nodes {settings.nodes_limit}")
            )
        report.record("history", check_history(py, cpp, version, settings.go_depth))
        if version in FULL_UCI:
            report.record("searchmoves", check_searchmoves(py, cpp, settings.go_depth))
        if version not in ONE_PLY:
            # A one-megabyte table forces replacements the default 16 MB never sees.
            for engine in (py, cpp):
                engine.send("setoption name Hash value 1")
            report.record("hash 1", check_go(py, cpp, fens[:6], f"go depth {settings.go_depth}"))
    finally:
        py.close()
        cpp.close()
    return report


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--versions", nargs="+", default=list(VERSIONS), choices=VERSIONS)
    parser.add_argument("--engine-dir", type=Path, default=DEFAULT_ENGINE_DIR)
    parser.add_argument("--full", action="store_true", help="deeper and wider checks")
    args = parser.parse_args()

    settings = Settings.full() if args.full else Settings()
    failed = False
    with tempfile.TemporaryDirectory(prefix="ce-tags-") as cache:
        for version in args.versions:
            start = time.perf_counter()
            report = check_version(version, args.engine_dir, Path(cache), settings)
            elapsed = time.perf_counter() - start
            status = "ok" if report.ok else "FAILED"
            checks = ", ".join(report.checks)
            print(f"{version:<5} {status:<6} {elapsed:6.1f}s  [{checks}]", flush=True)
            for failure in report.failures[:10]:
                print(f"      {failure}")
            failed |= not report.ok
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
