#!/usr/bin/env python3
"""Play the engine versions against each other with cutechess-cli.

Each tag from v3.5 to v8.1 has its own C++ binary (``make cpp-build``), so the whole
history of the engine can play in one tournament and show how much each phase added.

    python3 tools/tournament.py                                   # round robin, all versions
    python3 tools/tournament.py --versions v5 v6 v8.1 --games 40 --tc 5+0.05
    python3 tools/tournament.py --gauntlet v8.1 --depth 4         # v8.1 against the rest
    python3 tools/tournament.py --versions v6 v8.1 --sprt 0 5     # two engines, with SPRT
    python3 tools/tournament.py --python-tags v8.1 --versions v8.1  # C++ vs Python, same tag
    python3 tools/tournament.py make-openings                     # regenerate the book

PGN and the cutechess log go to ``tournaments/<timestamp>/``; the standings printed at
the end are computed from the PGN with ``engine.stats``.
"""

from __future__ import annotations

import argparse
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

from version_parity import DEFAULT_ENGINE_DIR, VERSIONS, cpp_binary, extract_tag  # noqa: E402

from engine.board import Position  # noqa: E402
from engine.eval import ClassicalEvaluator  # noqa: E402
from engine.search import Searcher, SearchLimits  # noqa: E402
from engine.selfplay import random_opening  # noqa: E402
from engine.stats import MatchResult  # noqa: E402

OPENINGS = ROOT / "data" / "openings.epd"
OUTPUT_ROOT = ROOT / "tournaments"


@dataclass(frozen=True)
class Entrant:
    name: str
    command: list[str]
    directory: Path | None = None

    def cutechess_args(self) -> list[str]:
        args = ["-engine", f"name={self.name}", f"cmd={self.command[0]}", "proto=uci"]
        args += [f"arg={arg}" for arg in self.command[1:]]
        if self.directory is not None:
            args.append(f"dir={self.directory}")
        return args


def cpp_entrants(versions: list[str], engine_dir: Path) -> list[Entrant]:
    entrants = []
    for version in versions:
        path = cpp_binary(engine_dir, version)
        if not path.exists():
            raise SystemExit(f"missing {path}; build the engines with `make cpp-build`")
        entrants.append(Entrant(version, [str(path.resolve())]))
    return entrants


def python_entrants(tags: list[str], cache: Path) -> list[Entrant]:
    """The original Python engines. ``python -m engine`` run from a tag's ``src``."""
    return [
        Entrant(f"py-{tag}", [sys.executable, "-u", "-m", "engine"], extract_tag(tag, cache))
        for tag in tags
    ]


def cutechess_command(args: argparse.Namespace, entrants: list[Entrant], out: Path) -> list[str]:
    command = [args.cutechess]
    for entrant in entrants:
        command += entrant.cutechess_args()

    each = ["proto=uci", f"option.Hash={args.hash}"]
    if args.depth is not None:
        each += ["tc=inf", f"depth={args.depth}"]
    elif args.nodes is not None:
        each += ["tc=inf", f"nodes={args.nodes}"]
    else:
        each += [f"tc={args.tc}"]
    command += ["-each", *each]

    if args.gauntlet:
        command += ["-tournament", "gauntlet"]
    else:
        command += ["-tournament", "round-robin"]
    # Two games per opening, colours reversed, so neither side gets the better half.
    command += ["-games", "2", "-rounds", str(max(1, args.games // 2)), "-repeat"]
    command += ["-concurrency", str(args.concurrency), "-recover"]
    command += ["-openings", f"file={args.openings}", "format=epd", "order=random"]
    command += ["-srand", str(args.seed), "-maxmoves", str(args.max_moves)]
    if args.adjudicate:
        command += ["-draw", "movenumber=40", "movecount=8", "score=10"]
        command += ["-resign", "movecount=4", "score=1000"]
    if args.sprt is not None:
        elo0, elo1 = args.sprt
        command += ["-sprt", f"elo0={elo0}", f"elo1={elo1}", "alpha=0.05", "beta=0.05"]
    if args.ponder:
        command.append("-pondering")
    command += ["-pgnout", str(out / "games.pgn")]
    return command


# --- Results ----------------------------------------------------------------------------------

_TAG = re.compile(r'^\[(\w+) "(.*)"\]$')


def read_results(pgn: str) -> list[tuple[str, str, str]]:
    """(white, black, result) for every finished game in a PGN file."""
    games = []
    tags: dict[str, str] = {}
    for line in pgn.splitlines():
        match = _TAG.match(line.strip())
        if match:
            tags[match.group(1)] = match.group(2)
            continue
        if line.strip() == "" and {"White", "Black", "Result"} <= tags.keys():
            if tags["Result"] in ("1-0", "0-1", "1/2-1/2"):
                games.append((tags["White"], tags["Black"], tags["Result"]))
            tags = {}
    if {"White", "Black", "Result"} <= tags.keys() and tags["Result"] in ("1-0", "0-1", "1/2-1/2"):
        games.append((tags["White"], tags["Black"], tags["Result"]))
    return games


def standings(games: list[tuple[str, str, str]]) -> dict[str, MatchResult]:
    """Each entrant's result against the rest of the field."""
    tally: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0])  # wins, losses, draws
    for white, black, result in games:
        if result == "1/2-1/2":
            tally[white][2] += 1
            tally[black][2] += 1
        else:
            winner, loser = (white, black) if result == "1-0" else (black, white)
            tally[winner][0] += 1
            tally[loser][1] += 1
    return {name: MatchResult(*counts) for name, counts in tally.items()}


def head_to_head(games: list[tuple[str, str, str]]) -> dict[tuple[str, str], float]:
    """Points scored by the first entrant against the second."""
    points: dict[tuple[str, str], float] = defaultdict(float)
    for white, black, result in games:
        white_points = {"1-0": 1.0, "0-1": 0.0}.get(result, 0.5)
        points[(white, black)] += white_points
        points[(black, white)] += 1.0 - white_points
    return points


def format_report(games: list[tuple[str, str, str]]) -> str:
    table = standings(games)
    ranked = sorted(table.items(), key=lambda item: item[1].score, reverse=True)
    names = [name for name, _ in ranked]
    lines = [f"{len(games)} games", ""]
    lines.append(f"{'#':>2} {'engine':<8} {'games':>5} {'score':>6}  elo vs field  [95% interval]")
    for rank, (name, result) in enumerate(ranked, start=1):
        low, high = result.elo_interval()
        lines.append(
            f"{rank:>2} {name:<8} {result.games:>5} {result.score:>6.3f}  "
            f"{result.elo:+8.1f}      [{low:+.0f}, {high:+.0f}]"
        )
    if len(names) > 2:
        points = head_to_head(games)
        lines += ["", "head to head (points scored by row against column)"]
        lines.append(" " * 9 + "".join(f"{name:>8}" for name in names))
        for row in names:
            cells = []
            for column in names:
                played = sum(1 for white, black, _ in games if {white, black} == {row, column})
                cells.append(
                    f"{'-':>8}" if row == column or not played else f"{points[(row, column)]:>8.1f}"
                )
            lines.append(f"{row:<9}" + "".join(cells))
    return "\n".join(lines)


# --- Openings ---------------------------------------------------------------------------------


def make_openings(count: int, plies: int, seed: int, margin: int) -> list[str]:
    """Random openings a shallow search considers roughly level, so games are fair."""
    rng = random.Random(seed)
    fens: list[str] = []
    seen = set()
    while len(fens) < count:
        pos = Position()
        for move in random_opening(rng, plies):
            pos.make_move(move)
        fen = pos.fen()
        if fen in seen:
            continue
        seen.add(fen)
        result = Searcher(ClassicalEvaluator(), hash_mb=1).search(pos, SearchLimits(depth=3))
        if result.best_move and abs(result.score) <= margin:
            fens.append(fen)
    return fens


def openings_command(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="tournament.py make-openings")
    parser.add_argument("--count", type=int, default=200)
    parser.add_argument("--plies", type=int, default=8)
    parser.add_argument("--seed", type=int, default=20261213)
    parser.add_argument("--margin", type=int, default=60, help="max |score| in cp")
    args = parser.parse_args(argv)
    fens = make_openings(args.count, args.plies, args.seed, args.margin)
    header = (
        f"# {len(fens)} balanced openings for tools/tournament.py: {args.plies} random plies,\n"
        f"# kept when a depth-3 search scores them within {args.margin} cp. Regenerate with\n"
        f"# `python3 tools/tournament.py make-openings --seed {args.seed}`.\n"
    )
    OPENINGS.write_text(header + "".join(f"{fen}\n" for fen in fens), encoding="utf-8")
    print(f"wrote {len(fens)} openings to {OPENINGS.relative_to(ROOT)}")
    return 0


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--versions", nargs="+", default=list(VERSIONS), choices=VERSIONS)
    parser.add_argument(
        "--python-tags",
        nargs="*",
        default=[],
        choices=VERSIONS,
        help="also enter these tags' original Python engines",
    )
    parser.add_argument(
        "--gauntlet", choices=VERSIONS, help="play this version against every other entrant only"
    )
    parser.add_argument("--engine-dir", type=Path, default=DEFAULT_ENGINE_DIR)
    limit = parser.add_mutually_exclusive_group()
    limit.add_argument("--tc", default="10+0.1", help="time control, seconds+increment")
    limit.add_argument("--depth", type=int, help="fixed search depth instead of a clock")
    limit.add_argument("--nodes", type=int, help="fixed node count instead of a clock")
    parser.add_argument("--games", type=int, default=20, help="games per pairing")
    parser.add_argument("--concurrency", type=int, default=2)
    parser.add_argument("--hash", type=int, default=16)
    parser.add_argument("--openings", type=Path, default=OPENINGS)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--max-moves", type=int, default=200)
    parser.add_argument("--no-adjudicate", dest="adjudicate", action="store_false")
    parser.add_argument("--sprt", nargs=2, type=float, metavar=("ELO0", "ELO1"))
    parser.add_argument("--ponder", action="store_true", help="let engines ponder (v7+)")
    parser.add_argument("--cutechess", default="cutechess-cli")
    parser.add_argument("--dry-run", action="store_true", help="print the command only")
    return parser.parse_args(argv)


def build_entrants(args: argparse.Namespace, out: Path) -> list[Entrant]:
    versions = [version for version in args.versions if version != args.gauntlet]
    if args.gauntlet:
        versions.insert(0, args.gauntlet)  # cutechess's gauntlet seed is the first engine
    entrants = cpp_entrants(versions, args.engine_dir)
    if args.python_tags:
        cache = Path(tempfile.mkdtemp(prefix="ce-tags-")) if args.dry_run else out / "tags"
        entrants += python_entrants(args.python_tags, cache)
    if len(entrants) < 2:
        raise SystemExit("a tournament needs at least two entrants")
    if args.sprt is not None and len(entrants) != 2:
        raise SystemExit("--sprt needs exactly two entrants")
    return entrants


def run_cutechess(command: list[str], out: Path, show_sprt: bool) -> int:
    shown = ("Finished game", "Elo difference") + (("SPRT",) if show_sprt else ())
    with (out / "cutechess.log").open("w", encoding="utf-8") as log:
        process = subprocess.Popen(
            command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, cwd=ROOT
        )
        assert process.stdout is not None
        for line in process.stdout:
            log.write(line)
            if line.startswith(shown):
                print(line.rstrip(), flush=True)
        return process.wait()


def main() -> int:
    if len(sys.argv) > 1 and sys.argv[1] == "make-openings":
        return openings_command(sys.argv[2:])

    args = parse_args(sys.argv[1:])
    out = OUTPUT_ROOT / time.strftime("%Y%m%d-%H%M%S")
    command = cutechess_command(args, build_entrants(args, out), out)
    if args.dry_run:
        print(subprocess.list2cmdline(command))
        return 0
    if shutil.which(args.cutechess) is None:
        raise SystemExit(f"{args.cutechess} not found; see README 'Install cutechess-cli'")

    out.mkdir(parents=True, exist_ok=True)
    print(f"writing to {out.relative_to(ROOT)}", flush=True)
    status = run_cutechess(command, out, args.sprt is not None)

    pgn = out / "games.pgn"
    games = read_results(pgn.read_text(encoding="utf-8")) if pgn.exists() else []
    report = format_report(games)
    (out / "standings.txt").write_text(report + "\n", encoding="utf-8")
    print()
    print(report)
    return status


if __name__ == "__main__":
    raise SystemExit(main())
