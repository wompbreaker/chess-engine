#!/usr/bin/env python3
"""Run an EPD test suite and report how many positions the engine solves.

A suite gives a position and the move or moves that solve it. Tracking the solve rate
across changes is the cheapest strength signal available, and unlike a self-play match
it gives an answer in seconds.

    python3 tools/epdsuite.py data/mates.epd --depth 4
    python3 tools/epdsuite.py data/mates.epd --movetime 500 --verbose
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from engine.board import Position
from engine.epd import EpdRecord, load_epd
from engine.eval import ClassicalEvaluator
from engine.move import move_to_uci
from engine.search import Searcher, SearchLimits


def solve(record: EpdRecord, limits: SearchLimits) -> tuple[bool, str, int, float]:
    """Search one position; return (solved, move played, nodes, seconds)."""
    searcher = Searcher(ClassicalEvaluator())
    start = time.perf_counter()
    result = searcher.search(Position(record.fen), limits)
    elapsed = time.perf_counter() - start
    uci = move_to_uci(result.best_move)
    return record.is_solved_by(uci), uci, result.nodes, elapsed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suite", type=Path)
    parser.add_argument("--depth", type=int, default=None)
    parser.add_argument("--movetime", type=int, default=None, help="milliseconds per position")
    parser.add_argument("--verbose", action="store_true", help="print every position")
    args = parser.parse_args()

    if args.depth is None and args.movetime is None:
        args.depth = 4

    records = load_epd(args.suite)
    limits = SearchLimits(depth=args.depth, movetime=args.movetime)

    solved = 0
    total_nodes = 0
    start = time.perf_counter()
    failures = []
    for index, record in enumerate(records, start=1):
        ok, uci, nodes, elapsed = solve(record, limits)
        solved += ok
        total_nodes += nodes
        if args.verbose or not ok:
            status = "ok  " if ok else "FAIL"
            expected = " ".join(record.best_moves) or "-"
            print(f"{status} {index:>3d}  played {uci:<6s} want {expected:<12s} {record.fen}")
        if not ok:
            failures.append(record)

    elapsed = time.perf_counter() - start
    percent = 100.0 * solved / len(records) if records else 0.0
    print(f"\nsolved {solved}/{len(records)} ({percent:.1f}%)")
    print(f"nodes {total_nodes}  time {elapsed:.2f}s")
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
