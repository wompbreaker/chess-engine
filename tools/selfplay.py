#!/usr/bin/env python3
"""Play a self-play match and report the Elo difference, with an SPRT verdict.

Compares two weight sets, or the same weights at different search limits. Results are
from the challenger's point of view.

    python3 tools/selfplay.py --pairs 25 --depth 3
    python3 tools/selfplay.py --pairs 50 --depth 3 --sprt
    python3 tools/selfplay.py --pairs 40 --depth 3 --record data/positions.txt

``--sprt`` stops as soon as the test is decided, which is usually far earlier than the
requested number of games.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from engine.eval.terms import DEFAULT_WEIGHTS, Weights
from engine.search import SearchLimits
from engine.selfplay import PlayerConfig, run_match
from engine.stats import MatchResult, sprt_bounds, sprt_llr, sprt_verdict


def load_weights(path: Path | None) -> Weights:
    """The default weights, overridden by any terms listed in a JSON file."""
    if path is None:
        return DEFAULT_WEIGHTS
    data = json.loads(path.read_text())
    weights = DEFAULT_WEIGHTS
    for name, value in data.items():
        if name == "piece_value":
            weights = replace(weights, piece_value=tuple(tuple(v) for v in value))
        elif isinstance(value, list):
            weights = weights.with_value(name, tuple(value))
        else:
            weights = weights.with_value(name, value)
    return weights


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pairs", type=int, default=20, help="openings, each played twice")
    parser.add_argument("--depth", type=int, default=3)
    parser.add_argument("--movetime", type=int, default=None)
    parser.add_argument("--opening-plies", type=int, default=4)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--challenger", type=Path, default=None, help="weights JSON")
    parser.add_argument("--baseline", type=Path, default=None, help="weights JSON")
    parser.add_argument("--sprt", action="store_true", help="stop as soon as decided")
    parser.add_argument("--elo0", type=float, default=0.0)
    parser.add_argument("--elo1", type=float, default=10.0)
    parser.add_argument("--record", type=Path, default=None, help="write labelled positions")
    args = parser.parse_args()

    limits = SearchLimits(depth=args.depth, movetime=args.movetime)
    challenger = PlayerConfig("challenger", limits, load_weights(args.challenger))
    baseline = PlayerConfig("baseline", limits, load_weights(args.baseline))

    lower, upper = sprt_bounds()

    def report(partial: MatchResult) -> bool:
        """Print the running result. True ends the match, once the SPRT is decided."""
        line = f"{partial.games:>4d} games  {partial}"
        decided = False
        if args.sprt:
            llr = sprt_llr(partial, args.elo0, args.elo1)
            line += f"  LLR {llr:+.2f} [{lower:.2f}, {upper:.2f}]"
            decided = sprt_verdict(partial, args.elo0, args.elo1) != "continue"
        print(line, flush=True)
        return decided

    result, positions = run_match(
        challenger,
        baseline,
        game_pairs=args.pairs,
        seed=args.seed,
        opening_plies=args.opening_plies,
        record_positions=args.record is not None,
        on_pair=report,
    )

    print(f"\nfinal: {result}")
    if args.sprt:
        verdict = sprt_verdict(result, args.elo0, args.elo1)
        print(f"SPRT LLR {sprt_llr(result, args.elo0, args.elo1):+.2f}  verdict: {verdict}")

    if args.record is not None:
        args.record.parent.mkdir(parents=True, exist_ok=True)
        args.record.write_text("\n".join(positions) + "\n")
        print(f"wrote {len(positions)} labelled positions to {args.record}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
