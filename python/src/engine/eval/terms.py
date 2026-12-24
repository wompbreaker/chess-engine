"""Tunable evaluation constants.

Every weight the classical evaluation uses lives here, as a ``(midgame, endgame)`` pair
in centipawns. Keeping them in one module means phase 8's Texel tuning has a single
place to fit, and makes it obvious what is a tuned number versus derived logic.

The values are hand-chosen from standard chess principles, not tuned. They are expected
to be wrong in detail and right in direction.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from math import sqrt
from typing import Any, Final

Score = tuple[int, int]

# --- Material -------------------------------------------------------------

#: Indexed by piece type (PAWN..KING). Kings are priceless, so they score zero.
PIECE_VALUE: Final[tuple[Score, ...]] = (
    (100, 115),  # pawn: worth more in endgames, where promotion is a real threat
    (320, 300),  # knight: loses value as the board empties
    (335, 320),  # bishop
    (500, 545),  # rook: gains value with open lines
    (960, 960),  # queen
    (0, 0),  # king
)

# --- Game phase -----------------------------------------------------------

#: Non-pawn material weights used to interpolate between midgame and endgame.
PHASE_WEIGHT: Final[tuple[int, ...]] = (0, 1, 1, 2, 4, 0)

#: Weight of a full starting array: 4 knights + 4 bishops + 4 rooks*2 + 2 queens*4.
TOTAL_PHASE: Final = 24

# --- Pawn structure -------------------------------------------------------

ISOLATED_PAWN: Final[Score] = (-14, -18)
DOUBLED_PAWN: Final[Score] = (-10, -24)
BACKWARD_PAWN: Final[Score] = (-8, -12)

#: Passed pawn bonus by the pawn's rank from its own side's view (rank 0 = own back rank).
PASSED_PAWN: Final[tuple[Score, ...]] = (
    (0, 0),
    (0, 10),
    (4, 18),
    (12, 36),
    (28, 66),
    (56, 112),
    (92, 178),
    (0, 0),
)

#: Extra for a passed pawn no enemy piece can get in front of.
PROTECTED_PASSER: Final[Score] = (8, 16)

# --- Piece bonuses --------------------------------------------------------

BISHOP_PAIR: Final[Score] = (24, 44)
ROOK_OPEN_FILE: Final[Score] = (26, 12)
ROOK_SEMI_OPEN_FILE: Final[Score] = (12, 6)
ROOK_ON_SEVENTH: Final[Score] = (18, 28)
KNIGHT_OUTPOST: Final[Score] = (22, 10)
BISHOP_OUTPOST: Final[Score] = (14, 6)

#: Bonus for the side to move, reflecting that having the move is worth something.
TEMPO: Final = 14

# --- King safety ----------------------------------------------------------

#: Missing own pawn in front of the king, per file of the three around it.
KING_SHIELD_MISSING: Final[Score] = (-18, 0)
#: The shield pawn exists but has advanced away from the king.
KING_SHIELD_ADVANCED: Final[Score] = (-8, 0)
#: No own pawn anywhere on a file next to the king.
KING_OPEN_FILE: Final[Score] = (-22, 0)

#: Attack weight per enemy piece type bearing on the king zone.
KING_ATTACKER_WEIGHT: Final[tuple[int, ...]] = (0, 20, 20, 40, 80, 0)

#: Scales the accumulated attack weight. Index is the number of distinct attackers, so a
#: lone attacker is harmless and three or more is dangerous.
KING_ATTACK_SCALE: Final[tuple[int, ...]] = (0, 0, 50, 75, 88, 94, 97, 99, 100, 100, 100)

# --- Mobility -------------------------------------------------------------


def _mobility_curve(max_moves: int, mg_scale: int, eg_scale: int) -> tuple[Score, ...]:
    """A concave curve from ``-scale`` to ``+scale`` over 0..``max_moves`` squares.

    Concave rather than linear because the first few squares of freedom matter far more
    than the difference between a very active piece and an extremely active one.
    """
    table = []
    for count in range(max_moves + 1):
        factor = (sqrt(count / max_moves) - 0.5) * 2
        table.append((round(mg_scale * factor), round(eg_scale * factor)))
    return tuple(table)


KNIGHT_MOBILITY: Final[tuple[Score, ...]] = _mobility_curve(8, 26, 30)
BISHOP_MOBILITY: Final[tuple[Score, ...]] = _mobility_curve(13, 30, 34)
ROOK_MOBILITY: Final[tuple[Score, ...]] = _mobility_curve(14, 20, 40)
QUEEN_MOBILITY: Final[tuple[Score, ...]] = _mobility_curve(27, 12, 26)

MOBILITY: Final[tuple[tuple[Score, ...] | None, ...]] = (
    None,  # pawn
    KNIGHT_MOBILITY,
    BISHOP_MOBILITY,
    ROOK_MOBILITY,
    QUEEN_MOBILITY,
    None,  # king
)


# --- Tunable weight set ---------------------------------------------------


@dataclass(frozen=True)
class Weights:
    """The scalar weights a tuner is allowed to change.

    Grouping them in one object means the evaluator can be handed a candidate weight set
    without touching module state, so several can be compared in the same process.
    Piece-square and mobility tables stay fixed; they are derived, not fitted.
    """

    piece_value: tuple[Score, ...] = PIECE_VALUE
    isolated_pawn: Score = ISOLATED_PAWN
    doubled_pawn: Score = DOUBLED_PAWN
    backward_pawn: Score = BACKWARD_PAWN
    passed_pawn: tuple[Score, ...] = PASSED_PAWN
    protected_passer: Score = PROTECTED_PASSER
    bishop_pair: Score = BISHOP_PAIR
    rook_open_file: Score = ROOK_OPEN_FILE
    rook_semi_open_file: Score = ROOK_SEMI_OPEN_FILE
    rook_on_seventh: Score = ROOK_ON_SEVENTH
    knight_outpost: Score = KNIGHT_OUTPOST
    bishop_outpost: Score = BISHOP_OUTPOST
    tempo: int = TEMPO

    def with_value(self, name: str, value: Any) -> Weights:
        """A copy with one named weight replaced. Used by the tuner."""
        return replace(self, **{name: value})

    def replace_piece_value(self, piece_type: int, midgame: int, endgame: int) -> Weights:
        """A copy with one piece type's (midgame, endgame) value replaced."""
        values = list(self.piece_value)
        values[piece_type] = (midgame, endgame)
        return replace(self, piece_value=tuple(values))


DEFAULT_WEIGHTS: Final = Weights()
