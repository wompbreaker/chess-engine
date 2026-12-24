"""Perft: count leaf nodes of the move tree to a fixed depth.

Perft is the only practical way to prove move generation correct. A single wrong,
missing or extra move anywhere changes the count, and comparing against published
numbers localises the bug to a position rather than leaving it to corrupt search
results silently later.

:func:`divide` reports the node count per root move, which is how a mismatch gets
narrowed down: find the root move whose subtree count is wrong, play it, and repeat.
"""

from .board import Position
from .move import move_to_uci
from .movegen import generate_pseudo_legal


def perft(pos: Position, depth: int) -> int:
    """Count the number of leaf nodes in the move tree to a given depth."""
    if depth <= 0:
        return 1

    us = pos.side_to_move
    them = us ^ 1
    total = 0
    for move in generate_pseudo_legal(pos):
        pos.make_move(move)
        if not pos.is_attacked_by(pos.king_square(us), them):
            # At depth 1 the legal move itself is the leaf, so skip a pointless recursion.
            total += 1 if depth == 1 else perft(pos, depth - 1)
        pos.unmake_move()
    return total


def divide(pos: Position, depth: int) -> dict[str, int]:
    """Node counts per legal root move, keyed by UCI string."""
    if depth <= 0:
        return {}

    us = pos.side_to_move
    them = us ^ 1
    counts: dict[str, int] = {}
    for move in generate_pseudo_legal(pos):
        pos.make_move(move)
        if not pos.is_attacked_by(pos.king_square(us), them):
            counts[move_to_uci(move)] = 1 if depth == 1 else perft(pos, depth - 1)
        pos.unmake_move()
    return counts
