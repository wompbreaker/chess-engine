#!/usr/bin/env python3
"""Fixed-depth search benchmark, used as a regression canary.

Node counts at a fixed depth are deterministic. If a change is meant to be behaviour
preserving and this number moves, the change did something unintended. If a change is
meant to prune more, this number should fall.

    python3 tools/bench.py                # run and print
    python3 tools/bench.py --check        # compare against the recorded baseline
    python3 tools/bench.py --save         # record a new baseline
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from engine.board import Position
from engine.eval import ClassicalEvaluator
from engine.move import move_to_uci
from engine.search import Searcher, SearchLimits
from engine.uci import BENCH_POSITIONS

BASELINE_PATH = Path(__file__).resolve().parent.parent / "data" / "bench.json"


def run(depth: int) -> dict[str, object]:
    """Search every bench position to ``depth`` and collect the node counts."""
    total = 0
    per_position = []
    start = time.perf_counter()
    for fen in BENCH_POSITIONS:
        searcher = Searcher(ClassicalEvaluator(), hash_mb=4)
        result = searcher.search(Position(fen), SearchLimits(depth=depth))
        total += result.nodes
        per_position.append(
            {"fen": fen, "nodes": result.nodes, "best": move_to_uci(result.best_move)}
        )
    elapsed = time.perf_counter() - start
    return {"depth": depth, "nodes": total, "positions": per_position, "seconds": elapsed}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--depth", type=int, default=4)
    parser.add_argument("--check", action="store_true", help="fail if the baseline moved")
    parser.add_argument("--save", action="store_true", help="record the current result")
    args = parser.parse_args()

    result = run(args.depth)
    for entry in result["positions"]:  # type: ignore[index]
        print(f"{entry['best']:<6s} {entry['nodes']:>9d}  {entry['fen']}")
    nodes = result["nodes"]
    seconds = float(result["seconds"])  # type: ignore[arg-type]
    print(f"\nbench depth {args.depth} nodes {nodes} time {seconds:.3f}s")
    print(f"nps {int(int(nodes) / max(seconds, 1e-9))}")

    if args.save:
        BASELINE_PATH.parent.mkdir(parents=True, exist_ok=True)
        BASELINE_PATH.write_text(json.dumps({"depth": args.depth, "nodes": nodes}, indent=2) + "\n")
        print(f"saved baseline to {BASELINE_PATH}")
        return 0

    if args.check:
        if not BASELINE_PATH.exists():
            print("no baseline recorded; run with --save", file=sys.stderr)
            return 2
        baseline = json.loads(BASELINE_PATH.read_text())
        if baseline["depth"] != args.depth:
            print(f"baseline is depth {baseline['depth']}, not {args.depth}", file=sys.stderr)
            return 2
        if baseline["nodes"] != nodes:
            delta = int(nodes) - int(baseline["nodes"])
            print(f"\nBENCH CHANGED: {baseline['nodes']} -> {nodes} ({delta:+d})")
            print("Expected if search behaviour changed; investigate if not.")
            return 1
        print(f"\nbench matches baseline ({nodes} nodes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
