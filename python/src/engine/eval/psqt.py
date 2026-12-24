"""Piece-square tables, generated from chess principles rather than written out.

Each table gives a positional bonus in centipawns for a piece standing on a square, from
**White's** point of view. Black reads the same table with the rank flipped.

Generating these keeps the reasoning visible: "knights want the centre" is a line of
code rather than 64 opaque numbers. They are deliberately modest, because the terms in
``classical.py`` (passed pawns, outposts, rook files, mobility) carry the positional
load. Phase 8's tuning will replace these values with fitted ones.
"""

from typing import Final

from ..types import PIECE_TYPE_NB, SQUARE_NB, Square
from .terms import Score


def _centrality(square: Square) -> int:
    """0 on the edge, 6 in the four central squares."""
    file, rank = square & 7, square >> 3
    return min(file, 7 - file) + min(rank, 7 - rank)


def _on_long_diagonal(square: Square) -> bool:
    file, rank = square & 7, square >> 3
    return file == rank or file + rank == 7


# Modest, because the passed-pawn term carries the real rank scaling.
_PAWN_ADVANCE_MG: Final = (0, 0, 2, 6, 14, 26, 44, 0)
_PAWN_ADVANCE_EG: Final = (0, 0, 6, 12, 22, 40, 70, 0)


def _pawn_table() -> tuple[list[int], list[int]]:
    mg = [0] * SQUARE_NB
    eg = [0] * SQUARE_NB
    for square in range(SQUARE_NB):
        file, rank = square & 7, square >> 3
        if rank in (0, 7):
            continue  # pawns cannot exist on the back ranks
        mg[square] = _PAWN_ADVANCE_MG[rank]
        eg[square] = _PAWN_ADVANCE_EG[rank]
        if rank in (3, 4):  # occupying the centre matters most on ranks 4 and 5
            if file in (3, 4):
                mg[square] += 14
            elif file in (2, 5):
                mg[square] += 6
        if square in (11, 12):  # d2 and e2: discourage leaving the centre pawns home
            mg[square] -= 12
    return mg, eg


def _knight_table() -> tuple[list[int], list[int]]:
    mg = []
    eg = []
    for square in range(SQUARE_NB):
        centre = _centrality(square)
        rank = square >> 3
        # Knights are short-range, so edge squares cost them a large share of their moves.
        mg.append(-40 + 13 * centre + (6 if rank in (3, 4, 5) else 0))
        eg.append(-36 + 12 * centre)
    return mg, eg


def _bishop_table() -> tuple[list[int], list[int]]:
    mg = []
    eg = []
    for square in range(SQUARE_NB):
        centre = _centrality(square)
        bonus = 10 if _on_long_diagonal(square) else 0
        mg.append(-14 + 5 * centre + bonus)
        eg.append(-12 + 4 * centre)
    return mg, eg


def _rook_table() -> tuple[list[int], list[int]]:
    mg = []
    eg = []
    for square in range(SQUARE_NB):
        file = square & 7
        # Only a mild file preference; open files and the seventh rank are scored
        # separately, where the actual pawn structure is known.
        mg.append(3 * min(file, 7 - file) - 4)
        eg.append(0)
    return mg, eg


def _queen_table() -> tuple[list[int], list[int]]:
    mg = []
    eg = []
    for square in range(SQUARE_NB):
        centre = _centrality(square)
        mg.append(-8 + 2 * centre)
        eg.append(-16 + 5 * centre)
    return mg, eg


def _king_table() -> tuple[list[int], list[int]]:
    mg = []
    eg = []
    for square in range(SQUARE_NB):
        centre = _centrality(square)
        file, rank = square & 7, square >> 3
        # Midgame: hide. Endgame: the king is a fighting piece and wants the centre.
        midgame = 26 - 9 * centre
        if rank == 0 and file in (1, 2, 6):
            midgame += 14  # the squares castling actually puts the king on
        mg.append(midgame)
        eg.append(-48 + 16 * centre)
    return mg, eg


_BUILDERS = (
    _pawn_table,
    _knight_table,
    _bishop_table,
    _rook_table,
    _queen_table,
    _king_table,
)


def _build() -> tuple[tuple[Score, ...], ...]:
    tables: list[tuple[Score, ...]] = []
    for build in _BUILDERS:
        mg, eg = build()
        tables.append(tuple(zip(mg, eg, strict=True)))
    return tuple(tables)


#: ``PSQT[piece_type][square]`` -> ``(midgame, endgame)``, from White's point of view.
PSQT: Final[tuple[tuple[Score, ...], ...]] = _build()

assert len(PSQT) == PIECE_TYPE_NB
