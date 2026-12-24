"""Perft divide, with automatic bisection against python-chess.

Plain divide prints the engine's node count per root move::

    python3 tools/perft_divide.py --depth 4 --fen "<fen>"

``--bisect`` compares every root move against python-chess and, on a mismatch, walks
into the offending move and repeats until it reaches the shallowest position that is
wrong. That position and its move-set difference is almost always the bug::

    python3 tools/perft_divide.py --depth 5 --bisect
"""

from __future__ import annotations

import argparse
from pathlib import Path

import chess

from engines import binary_path
from uci import UciProcess


def reference_perft(board: chess.Board, depth: int) -> int:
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


def reference_divide(fen: str, depth: int) -> dict[str, int]:
    board = chess.Board(fen)
    counts = {}
    for move in board.legal_moves:
        board.push(move)
        counts[move.uci()] = reference_perft(board, depth - 1)
        board.pop()
    return counts


def bisect(engine: UciProcess, fen: str, depth: int, path: list[str]) -> bool:
    """Descend into the first mismatching move. Returns True if a mismatch was found."""
    ours = engine.divide(fen, depth)
    theirs = reference_divide(fen, depth)

    extra = sorted(set(ours) - set(theirs))
    missing = sorted(set(theirs) - set(ours))
    if extra or missing:
        report(fen, path, extra, missing)
        return True

    for uci in sorted(ours):
        if ours[uci] == theirs[uci]:
            continue
        print(f"{' '.join(path) or '(root)'}: {uci} gives {ours[uci]}, expected {theirs[uci]}")
        board = chess.Board(fen)
        board.push_uci(uci)
        # If the child looks right on its own, the engine only goes wrong by playing the
        # move, so the parent and this move are the shallowest description of the bug.
        if depth == 1 or not bisect(engine, board.fen(), depth - 1, [*path, uci]):
            report(fen, [*path, uci], [], [])
        return True
    return False


def report(fen: str, path: list[str], extra: list[str], missing: list[str]) -> None:
    print("\n=== shallowest wrong position ===")
    print(f"path:  {' '.join(path) if path else '(root)'}")
    print(f"fen:   {fen}")
    print(chess.Board(fen))
    if extra:
        print(f"\nillegal moves generated: {' '.join(extra)}")
    if missing:
        print(f"\nlegal moves missing: {' '.join(missing)}")
    if not extra and not missing:
        print("\nthe move sets agree here; look at how the last move is made or unmade")


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--fen", default=chess.STARTING_FEN)
    parser.add_argument("--depth", type=int, default=4)
    parser.add_argument(
        "--bisect",
        action="store_true",
        help="compare against python-chess and locate the shallowest wrong position",
    )
    parser.add_argument("--moves", nargs="*", default=[], help="UCI moves to play first")
    parser.add_argument("--engine", type=Path, default=binary_path("dev"), help="a UCI engine")
    args = parser.parse_args()
    if args.depth < 1:
        parser.error("--depth must be at least 1")

    board = chess.Board(args.fen)
    for uci in args.moves:
        board.push_uci(uci)
    fen = board.fen()

    engine = UciProcess([str(args.engine)])
    try:
        if args.bisect:
            print(f"comparing depth {args.depth} against python-chess ...")
            if bisect(engine, fen, args.depth, []):
                return 1
        counts = engine.divide(fen, args.depth)
        if args.bisect:
            print(f"no mismatch: perft({args.depth}) = {sum(counts.values())}")
            return 0
        for uci, count in counts.items():
            print(f"{uci}: {count}")
        print(f"\nnodes {sum(counts.values())}  moves {len(counts)}")
        return 0
    finally:
        engine.close()


if __name__ == "__main__":
    raise SystemExit(main())
