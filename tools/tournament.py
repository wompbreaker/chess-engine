#!/usr/bin/env python3
"""Play the engine versions against each other with cutechess-cli.

Each tag from v3.5 to v8.1 has its own C++ binary (``make cpp-build``), so the whole
history of the engine can play in one tournament and show how much each phase added.

    python3 tools/tournament.py                                   # round robin, all versions
    python3 tools/tournament.py --versions v5 v6 v8.1 --games 40 --tc 5+0.05
    python3 tools/tournament.py --gauntlet v8.1 --depth 4         # v8.1 against the rest
    python3 tools/tournament.py --versions v6 v8.1 --sprt 0 5     # two engines, with SPRT
    python3 tools/tournament.py --python-tags v8.1 --versions v8.1  # C++ vs Python, same tag
    python3 tools/tournament.py make-openings                     # regenerate the openings
    python3 tools/tournament.py progression tournaments/*_match_* # chart a chain of matches
    python3 tools/tournament.py plot tournaments/<run>            # redraw a run's charts

PGN and the cutechess log go to ``tournaments/<run>/``; the standings printed at the
end are computed from the PGN with ``engine.stats``. They are also charted in
``plots.png``, which needs matplotlib (``uv run`` provides it).

A run is named ``<date>_<time>_<format>_<engines>_<limit>``, for example
``2026-12-14_153000_roundrobin_v3.5-to-v8.1_tc10+0.1``. The format is ``roundrobin``,
``gauntlet``, ``match`` (two engines) or ``sprt``.
"""

from __future__ import annotations

import argparse
import itertools
import math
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
from engine.stats import MatchResult, score_to_elo  # noqa: E402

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
    command += ["-openings", f"file={args.openings}", "format=epd", "order=sequential"]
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


# --- Run names --------------------------------------------------------------------------------


def engine_group(versions: list[str], prefix: str = "") -> str:
    """``v5+v8``, or ``v3.5-to-v8.1`` for three or more consecutive releases."""
    ordered = sorted(set(versions), key=VERSIONS.index)
    if not ordered:
        return ""
    first, last = VERSIONS.index(ordered[0]), VERSIONS.index(ordered[-1])
    if len(ordered) > 2 and last - first + 1 == len(ordered):
        return f"{prefix}{ordered[0]}-to-{ordered[-1]}"
    return "+".join(prefix + version for version in ordered)


def run_name(args: argparse.Namespace, started: time.struct_time) -> str:
    """The directory name for a run: ``<date>_<time>_<format>_<engines>_<limit>``."""
    versions = [version for version in args.versions if version != args.gauntlet]
    python = [f"py-{tag}" for tag in args.python_tags]
    groups = [engine_group(versions), engine_group(args.python_tags, "py-")]
    field = "+".join(group for group in groups if group)

    if args.gauntlet:
        kind, engines = "gauntlet", f"{args.gauntlet}-vs-{field}"
    elif len(versions) + len(python) == 2:
        # Keep the order given: SPRT measures the first engine against the second.
        kind, engines = "match", "-vs-".join(versions + python)
    else:
        kind, engines = "roundrobin", field
    if args.sprt is not None:
        kind = "sprt"

    if args.depth is not None:
        limit = f"depth{args.depth}"
    elif args.nodes is not None:
        limit = f"nodes{args.nodes}"
    else:
        # "40/60" and "1:00" are not valid in a file name everywhere.
        limit = "tc" + args.tc.replace("/", "in").replace(":", "m")

    return "_".join([time.strftime("%Y-%m-%d_%H%M%S", started), kind, engines, limit])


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


def read_endings(pgn: str) -> list[tuple[str, str, str, str]]:
    """(white, black, result, how it ended) for every finished game in a PGN file."""
    games = []
    for game in re.split(r"(?m)^(?=\[Event )", pgn):
        tags: dict[str, str] = {}
        movetext = []
        for line in game.splitlines():
            match = _TAG.match(line.strip())
            if match:
                tags[match.group(1)] = match.group(2)
            else:
                movetext.append(line.strip())
        if tags.get("Result") not in ("1-0", "0-1", "1/2-1/2"):
            continue
        # cutechess gives the reason in the last comment, which may wrap across lines.
        comments = re.findall(r"\{([^}]*)\}", " ".join(movetext))
        ending = classify_ending(comments[-1] if comments else "")
        games.append((tags["White"], tags["Black"], tags["Result"], ending))
    return games


def classify_ending(comment: str) -> str:
    if "adjudication" in comment:
        return "adjudication"
    if "Draw by" in comment:
        return "rule"
    if " mates" in comment:
        return "checkmate"
    if any(word in comment for word in ("on time", "disconnects", "illegal move", "stalls")):
        return "forfeit"
    return "unknown"


def release_order(names: set[str]) -> list[str]:
    """Oldest version first, each tag's Python engine right after its C++ port."""

    def key(name: str) -> tuple[int, bool, str]:
        tag = name.removeprefix("py-")
        index = VERSIONS.index(tag) if tag in VERSIONS else len(VERSIONS)
        return index, name.startswith("py-"), name

    return sorted(names, key=key)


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


# --- Plots ------------------------------------------------------------------------------------


def draw_plots(pgn: str, path: Path) -> bool:
    """Chart the finished games into ``path``; False if there was nothing to draw with."""
    games = read_results(pgn)
    if not games:
        print("no finished games to plot")
        return False
    try:
        from tournament_plot import save_plots  # noqa: PLC0415  (matplotlib is optional)
    except ImportError as error:
        print(f"no plots, {error}; run with `uv run python tools/tournament.py`")
        return False
    table = standings(games)
    names = release_order(set(table))
    save_plots(
        path,
        names=names,
        games=games,
        table=table,
        points=head_to_head(games),
        endings=read_endings(pgn),
    )
    print(f"plots written to {path}")
    return True


def plot_command(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="tournament.py plot")
    parser.add_argument("directory", type=Path, help="a tournaments/<run> directory")
    args = parser.parse_args(argv)
    pgn = args.directory / "games.pgn"
    if not pgn.exists():
        raise SystemExit(f"missing {pgn}")
    return 0 if draw_plots(pgn.read_text(encoding="utf-8"), args.directory / "plots.png") else 1


# --- Progression ------------------------------------------------------------------------------

_POINTS = {"1-0": 1.0, "0-1": 0.0, "1/2-1/2": 0.5}
Z95 = 1.959964


@dataclass(frozen=True)
class Step:
    """One two-engine match, from the newer version's point of view."""

    newer: str
    older: str
    result: MatchResult
    pairs: list[float]  # the newer engine's points in each colour-reversed pair, 0 to 2

    @property
    def elo(self) -> float:
        return self.result.elo

    @property
    def elo_interval(self) -> tuple[float, float]:
        """95% interval. Scored by pairs (pentanomial) when the games pair up, as they
        do with ``-repeat``: the two games of an opening are not independent, and
        treating them as if they were overstates the noise."""
        n = len(self.pairs)
        if n < 2:
            return self.result.elo_interval()
        mean = sum(self.pairs) / (2 * n)
        variance = sum((p / 2 - mean) ** 2 for p in self.pairs) / n
        margin = Z95 * math.sqrt(variance / n)
        return score_to_elo(max(0.0, mean - margin)), score_to_elo(min(1.0, mean + margin))

    @property
    def sigma(self) -> float:
        """One standard error in Elo, from the half-width of the interval."""
        low, high = self.elo_interval
        return (high - low) / (2 * Z95)


def read_pairs(pgn: str, newer: str) -> list[float]:
    """``newer``'s points in each opening played twice, once with each colour.

    cutechess gives both games of a pair the same Round and FEN, so they pair up even
    when concurrent games finish out of order. Games without a partner are left out.
    """
    games: dict[tuple[str, str], list[tuple[str, str, str]]] = defaultdict(list)
    for game in re.split(r"(?m)^(?=\[Event )", pgn):
        tags: dict[str, str] = {}
        for line in game.splitlines():
            match = _TAG.match(line.strip())
            if match:
                tags[match.group(1)] = match.group(2)
        if tags.get("Result") in _POINTS and "Round" in tags:
            key = (tags["Round"], tags.get("FEN", ""))
            games[key].append((tags["White"], tags["Black"], tags["Result"]))
    pairs = []
    for pair in games.values():
        if len(pair) != 2 or pair[0][0] != pair[1][1]:
            continue
        points = 0.0
        for white, _, result in pair:
            points += _POINTS[result] if white == newer else 1.0 - _POINTS[result]
        pairs.append(points)
    return pairs


def read_step(directory: Path) -> Step:
    pgn_path = directory / "games.pgn"
    if not pgn_path.exists():
        raise SystemExit(f"missing {pgn_path}")
    pgn = pgn_path.read_text(encoding="utf-8")
    table = standings(read_results(pgn))
    if len(table) != 2:
        raise SystemExit(f"{directory} is not a two-engine match ({len(table)} engines)")
    older, newer = release_order(set(table))
    return Step(newer, older, table[newer], read_pairs(pgn, newer))


def chain_steps(steps: list[Step]) -> list[Step]:
    """The matches oldest first, each starting where the last one ended."""
    names = release_order({name for step in steps for name in (step.older, step.newer)})
    ordered = sorted(steps, key=lambda step: (names.index(step.older), names.index(step.newer)))
    for before, after in itertools.pairwise(ordered):
        if after.older != before.newer:
            raise SystemExit(
                f"the matches do not form a chain: {before.older}-{before.newer} is followed "
                f"by {after.older}-{after.newer}; play each version against the one before it"
            )
    return ordered


def cumulative(steps: list[Step]) -> list[tuple[str, float, float]]:
    """(version, Elo above the first version, standard error) along the chain."""
    points = [(steps[0].older, 0.0, 0.0)]
    total, variance = 0.0, 0.0
    for step in steps:
        total += step.elo
        variance += step.sigma**2  # independent matches: their variances add
        points.append((step.newer, total, math.sqrt(variance)))
    return points


def format_progression(steps: list[Step]) -> str:
    """A Markdown table of the chain, ready for the README."""
    totals = cumulative(steps)
    lines = [
        f"Elo of each release against the one before it, {steps[0].older} = 0. "
        "Intervals are 95%, scored by colour-reversed pairs.",
        "",
        "| Step | Games | W / D / L | Draws | Elo | 95% interval | Total Elo |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for step, (_, total, error) in zip(steps, totals[1:], strict=True):
        r = step.result
        low, high = step.elo_interval
        lines.append(
            f"| {step.newer} vs {step.older} | {r.games} | {r.wins} / {r.draws} / {r.losses} "
            f"| {100 * r.draws / max(1, r.games):.0f}% | {step.elo:+.0f} "
            f"| [{low:+.0f}, {high:+.0f}] | {total:+.0f} ± {Z95 * error:.0f} |"
        )
    return "\n".join(lines)


def progression_command(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="tournament.py progression",
        description="Chart a chain of two-engine matches (v4 vs v3.5, v5 vs v4, ...).",
    )
    parser.add_argument("directories", type=Path, nargs="+", help="tournaments/<run> matches")
    parser.add_argument(
        "--out",
        type=Path,
        default=OUTPUT_ROOT / "progression.png",
        help="the chart; the Markdown table goes next to it as .md",
    )
    args = parser.parse_args(argv)
    steps = chain_steps([read_step(directory) for directory in args.directories])
    table = format_progression(steps)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.with_suffix(".md").write_text(table + "\n", encoding="utf-8")
    print(table)
    try:
        from tournament_plot import save_progression  # noqa: PLC0415  (matplotlib is optional)
    except ImportError as error:
        print(f"no chart, {error}; run with `uv run python tools/tournament.py`")
        return 1
    save_progression(args.out, steps=steps, totals=cumulative(steps))
    print(f"\nchart written to {args.out}, table to {args.out.with_suffix('.md')}")
    return 0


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
    parser.add_argument("--count", type=int, default=600)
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
    parser.add_argument("--no-plot", dest="plot", action="store_false", help="skip plots.png")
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
    if len(sys.argv) > 1 and sys.argv[1] == "plot":
        return plot_command(sys.argv[2:])
    if len(sys.argv) > 1 and sys.argv[1] == "progression":
        return progression_command(sys.argv[2:])

    args = parse_args(sys.argv[1:])
    out = OUTPUT_ROOT / run_name(args, time.localtime())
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
    text = pgn.read_text(encoding="utf-8") if pgn.exists() else ""
    report = format_report(read_results(text))
    (out / "standings.txt").write_text(report + "\n", encoding="utf-8")
    print()
    print(report)
    if args.plot:
        print()
        try:
            draw_plots(text, out / "plots.png")
        except Exception as error:  # the games are played; a chart must not fail the run
            print(f"plotting failed: {error!r}")
    return status


if __name__ == "__main__":
    raise SystemExit(main())
