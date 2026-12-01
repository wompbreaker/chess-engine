#!/usr/bin/env python3
"""Perft divide, with automatic bisection against python-chess.

Plain divide prints the node count per root move::

    python3 tools/perft_divide.py --depth 4 --fen "<fen>"

``--bisect`` compares every root move against python-chess and, on a mismatch, walks
into the offending move and repeats until it reaches the shallowest position that is
wrong. That position and its move-set difference is almost always the bug::

    python3 tools/perft_divide.py --depth 5 --bisect
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import chess

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from engine.board import Position
from engine.move import move_to_uci
from engine.movegen import generate_legal, move_from_uci
from engine.perft import divide, perft
from engine.types import STARTING_FEN


def reference_divide(fen: str, depth: int) -> dict[str, int]:
    board = chess.Board(fen)
    counts = {}
    for move in board.legal_moves:
        board.push(move)
        counts[move.uci()] = reference_perft(board, depth - 1)
        board.pop()
    return counts


def reference_perft(board, depth: int) -> int:
    if depth == 0:
        return 1
    if depth == 1:
        return board.legal_moves.count()
    total = 0
    for move in board.legal_moves:
        board.push(move)
        total += reference_perft(board, depth - 1)
        board.pop()
    return total


def run_divide(fen: str, depth: int) -> None:
    pos = Position(fen)
    start = time.perf_counter()
    counts = divide(pos, depth)
    elapsed = time.perf_counter() - start
    for uci in sorted(counts):
        print(f"{uci}: {counts[uci]}")
    total = sum(counts.values())
    print(f"\nnodes {total}  moves {len(counts)}  time {elapsed:.2f}s", end="")
    print(f"  nps {int(total / elapsed):,}" if elapsed > 0 else "")


def bisect(fen: str, depth: int, path: list[str]) -> bool:
    """Descend into the first mismatching move. Returns True if a mismatch was found."""
    ours = divide(Position(fen), depth)
    theirs = reference_divide(fen, depth)

    only_ours = sorted(set(ours) - set(theirs))
    only_theirs = sorted(set(theirs) - set(ours))
    if only_ours or only_theirs:
        report(fen, path, only_ours, only_theirs)
        return True

    for uci in sorted(ours):
        if ours[uci] == theirs[uci]:
            continue
        print(f"{' '.join(path) or '(root)'}: {uci} gives {ours[uci]}, expected {theirs[uci]}")
        if depth == 1:
            report(fen, [*path, uci], [], [])
            return True
        pos = Position(fen)
        pos.make_move(move_from_uci(pos, uci))
        return bisect(pos.fen(), depth - 1, [*path, uci])

    return False


def report(fen: str, path: list[str], only_ours: list[str], only_theirs: list[str]) -> None:
    pos = Position(fen)
    print("\n=== shallowest wrong position ===")
    print(f"path:  {' '.join(path) if path else '(root)'}")
    print(f"fen:   {fen}")
    print(pos)
    if only_ours:
        print(f"\nwe generate these illegally: {' '.join(only_ours)}")
    if only_theirs:
        print(f"\nwe are missing these legal moves: {' '.join(only_theirs)}")
    if not only_ours and not only_theirs:
        print("\nmove sets agree here; the discrepancy is deeper in the tree")
    print(f"\nour legal moves ({len(generate_legal(pos))}):")
    print("  " + " ".join(sorted(move_to_uci(m) for m in generate_legal(pos))))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fen", default=STARTING_FEN)
    parser.add_argument("--depth", type=int, default=4)
    parser.add_argument(
        "--bisect",
        action="store_true",
        help="compare against python-chess and locate the shallowest wrong position",
    )
    parser.add_argument("--moves", nargs="*", default=[], help="UCI moves to play first")
    args = parser.parse_args()

    pos = Position(args.fen)
    for uci in args.moves:
        pos.make_move(move_from_uci(pos, uci))
    fen = pos.fen()

    if not args.bisect:
        run_divide(fen, args.depth)
        return 0

    print(f"comparing depth {args.depth} against python-chess ...")
    if bisect(fen, args.depth, []):
        return 1
    print(f"no mismatch: perft({args.depth}) = {perft(Position(fen), args.depth)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
