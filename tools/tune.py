#!/usr/bin/env python3
"""Texel tuning: fit evaluation weights to real game results.

The idea is simple. Take many positions, each labelled with the result of the game it
came from. Squash the static evaluation through a sigmoid so it reads as a win
probability, and choose the weights that minimise the squared error against those
results. The evaluation stops being a collection of guesses and starts being a fit to
evidence.

    python3 tools/selfplay.py --pairs 40 --depth 2 --record data/positions.txt
    python3 tools/tune.py data/positions.txt --out data/tuned.json

Only scalar weights are fitted; piece-square and mobility tables are derived, not fitted.
Optimisation is coordinate descent: simple, needs no gradients, and is easy to watch.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from engine.board import Position
from engine.eval import ClassicalEvaluator
from engine.eval.terms import DEFAULT_WEIGHTS, Weights
from engine.types import BISHOP, KNIGHT, PAWN, QUEEN, ROOK, WHITE

#: Scalar (midgame, endgame) weights worth fitting.
SCALAR_TERMS = (
    "isolated_pawn",
    "doubled_pawn",
    "backward_pawn",
    "protected_passer",
    "bishop_pair",
    "rook_open_file",
    "rook_semi_open_file",
    "rook_on_seventh",
    "knight_outpost",
    "bishop_outpost",
)

TUNED_PIECES = (PAWN, KNIGHT, BISHOP, ROOK, QUEEN)


def load_dataset(path: Path, limit: int | None = None) -> list[tuple[Position, float]]:
    """Each line is ``<fen> <result>``, the result being white-relative."""
    dataset = []
    for line in path.read_text().splitlines():
        parsed_line = line.strip()
        if not parsed_line or parsed_line.startswith("#"):
            continue
        fen, _, label = parsed_line.rpartition(" ")
        try:
            dataset.append((Position(fen), float(label)))
        except ValueError:
            continue
        if limit and len(dataset) >= limit:
            break
    return dataset


def white_score(evaluator: ClassicalEvaluator, pos: Position) -> int:
    """Evaluation from White's point of view, since labels are white-relative."""
    score = evaluator.evaluate(pos)
    return score if pos.side_to_move == WHITE else -score


def mean_squared_error(weights: Weights, dataset: list[tuple[Position, float]], k: float) -> float:
    evaluator = ClassicalEvaluator(weights)
    total = 0.0
    scale = -k / 400.0
    for pos, result in dataset:
        prediction = 1.0 / (1.0 + math.exp(scale * white_score(evaluator, pos)))
        total += (result - prediction) ** 2
    return total / len(dataset)


def best_k(weights: Weights, dataset: list[tuple[Position, float]]) -> float:
    """Scaling that maps centipawns onto win probability for this dataset."""
    best, best_error = 1.0, float("inf")
    for step in range(1, 41):
        k = step / 10.0
        error = mean_squared_error(weights, dataset, k)
        if error < best_error:
            best, best_error = k, error
    return best


def tune(  # noqa: PLR0913, PLR0917
    weights: Weights,
    dataset: list[tuple[Position, float]],
    k: float,
    passes: int = 3,
    step: int = 8,
    verbose: bool = True,
) -> Weights:
    """Coordinate descent: nudge one weight at a time, keeping what lowers the error."""
    error = mean_squared_error(weights, dataset, k)
    if verbose:
        print(f"start error {error:.6f}")

    for pass_number in range(1, passes + 1):
        improved = False
        for name, index in _parameters():
            for direction in (step, -step):
                candidate = _nudge(weights, name, index, direction)
                candidate_error = mean_squared_error(candidate, dataset, k)
                if candidate_error < error - 1e-9:
                    weights, error = candidate, candidate_error
                    improved = True
                    if verbose:
                        print(f"  {name}[{index}] {direction:+d}  error {error:.6f}")
                    break
        if verbose:
            print(f"pass {pass_number}: error {error:.6f}")
        if not improved:
            break
    return weights


def _parameters() -> list[tuple[str, int]]:
    """Every tunable number, as a (field, slot) pair."""
    params: list[tuple[str, int]] = []
    for piece_type in TUNED_PIECES:
        params.append((f"piece_value:{piece_type}", 0))
        params.append((f"piece_value:{piece_type}", 1))
    for name in SCALAR_TERMS:
        params.append((name, 0))
        params.append((name, 1))
    params.append(("tempo", 0))
    return params


def _nudge(weights: Weights, name: str, index: int, delta: int) -> Weights:
    if name == "tempo":
        return replace(weights, tempo=weights.tempo + delta)
    if name.startswith("piece_value:"):
        piece_type = int(name.split(":")[1])
        mg, eg = weights.piece_value[piece_type]
        if index == 0:
            mg += delta
        else:
            eg += delta
        return weights.replace_piece_value(piece_type, mg, eg)
    current = getattr(weights, name)
    values = list(current)
    values[index] += delta
    return weights.with_value(name, tuple(values))


def to_json(weights: Weights) -> str:
    """Serialise the fitted weights in the format ``selfplay.py`` loads."""
    payload: dict[str, object] = {
        "piece_value": [list(value) for value in weights.piece_value],
        "tempo": weights.tempo,
    }
    for name in SCALAR_TERMS:
        payload[name] = list(getattr(weights, name))
    return json.dumps(payload, indent=2)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("--limit", type=int, default=None, help="use at most this many positions")
    parser.add_argument("--passes", type=int, default=3)
    parser.add_argument("--step", type=int, default=8, help="centipawns per adjustment")
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    dataset = load_dataset(args.dataset, args.limit)
    if not dataset:
        print("dataset is empty", file=sys.stderr)
        return 2
    print(f"{len(dataset)} positions")

    start = time.perf_counter()
    k = best_k(DEFAULT_WEIGHTS, dataset)
    print(f"scaling k = {k:.2f}")

    before = mean_squared_error(DEFAULT_WEIGHTS, dataset, k)
    tuned = tune(DEFAULT_WEIGHTS, dataset, k, passes=args.passes, step=args.step)
    after = mean_squared_error(tuned, dataset, k)

    print(f"\nerror {before:.6f} -> {after:.6f}  ({100 * (before - after) / before:+.2f}%)")
    print(f"time {time.perf_counter() - start:.1f}s")

    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(to_json(tuned) + "\n")
        print(f"wrote {args.out}")
        print("\nValidate with a match before trusting it:")
        print(f"  python3 tools/selfplay.py --pairs 50 --sprt --challenger {args.out}")
    else:
        print(to_json(tuned))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
