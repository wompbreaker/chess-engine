"""Run an EPD test suite and report how many positions the engine solves.

A suite gives a position and the move or moves that solve it. Tracking the solve rate
across changes is the cheapest strength signal available, and unlike a match it gives
an answer in seconds.

    python3 tools/epdsuite.py data/mates.epd --depth 4
    python3 tools/epdsuite.py data/mates.epd --movetime 500 --verbose
    python3 tools/epdsuite.py data/mates.epd --engine engines/v8.1/chess-engine
"""

from __future__ import annotations

import argparse
import time
from pathlib import Path

from engines import binary_path
from epd import EpdRecord, load_epd
from uci import UciProcess


def solve(engine: UciProcess, record: EpdRecord, go: str) -> tuple[bool, str, int]:
    """Search one position; return (solved, move played, nodes)."""
    engine.send("ucinewgame")
    engine.send(f"position fen {record.fen}")
    lines = engine.ask(go, lambda line: line.startswith("bestmove"))
    nodes = 0
    for line in lines:
        tokens = line.split()
        if "nodes" in tokens:
            nodes = int(tokens[tokens.index("nodes") + 1])
    uci = lines[-1].split()[1]
    return record.is_solved_by(uci), uci, nodes


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("suite", type=Path)
    limit = parser.add_mutually_exclusive_group()
    limit.add_argument("--depth", type=int, default=4)
    limit.add_argument("--movetime", type=int, help="milliseconds per position")
    parser.add_argument("--verbose", action="store_true", help="print every position")
    parser.add_argument("--engine", type=Path, default=binary_path("dev"), help="a UCI engine")
    args = parser.parse_args()

    go = f"go depth {args.depth}" if args.movetime is None else f"go movetime {args.movetime}"
    records = load_epd(args.suite)
    solved = 0
    total_nodes = 0
    start = time.perf_counter()
    engine = UciProcess([str(args.engine)])
    try:
        for index, record in enumerate(records, start=1):
            ok, uci, nodes = solve(engine, record, go)
            solved += ok
            total_nodes += nodes
            if args.verbose or not ok:
                status = "ok  " if ok else "FAIL"
                expected = " ".join(record.best_moves) or "-"
                print(f"{status} {index:>3d}  played {uci:<6s} want {expected:<12s} {record.fen}")
    finally:
        engine.close()

    elapsed = time.perf_counter() - start
    percent = 100.0 * solved / len(records) if records else 0.0
    print(f"\nsolved {solved}/{len(records)} ({percent:.1f}%)")
    print(f"nodes {total_nodes}  time {elapsed:.2f}s")
    return 0 if solved == len(records) else 1


if __name__ == "__main__":
    raise SystemExit(main())
