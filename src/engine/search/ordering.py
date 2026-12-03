"""Move ordering.

Alpha-beta prunes a branch as soon as it finds a move good enough to refute it, so the
sooner good moves are tried, the smaller the tree. This is the highest-value optimisation
in the whole search, usually worth more than every pruning trick combined.

Moves are scored into bands that never overlap:

1. the transposition table's move, which was best last time this position was seen
2. promotions
3. captures that win material, by most-valuable-victim / least-valuable-attacker
4. killers: quiet moves that caused a cutoff elsewhere at this same ply
5. remaining quiet moves, by how often they have caused cutoffs anywhere
6. captures that lose material, verified by static exchange evaluation
"""

from __future__ import annotations

from ..attacks import (
    KING_ATTACKS,
    KNIGHT_ATTACKS,
    PAWN_ATTACKS,
    bishop_attacks,
    rook_attacks,
)
from ..bitboard import SQUARE_BB
from ..board import Position
from ..eval.terms import PIECE_VALUE
from ..move import CAPTURE_BIT, EP_CAPTURE, PROMOTION_BIT
from ..types import (
    BISHOP,
    KING,
    KNIGHT,
    NO_PIECE,
    PAWN,
    PIECE_TYPE_NB,
    QUEEN,
    ROOK,
    Move,
    Square,
)

#: Midgame values, used for exchange arithmetic rather than evaluation.
VALUE = (*(PIECE_VALUE[pt][0] for pt in range(PIECE_TYPE_NB - 1)), 20_000)

_TT_MOVE = 1 << 24
_PROMOTION = 1 << 23
_GOOD_CAPTURE = 1 << 22
_KILLER = 1 << 21
_BAD_CAPTURE = -(1 << 22)

#: Keeps the history table from saturating and drowning out newer information.
_HISTORY_MAX = 1 << 20

MAX_KILLER_PLY = 130


def see(pos: Position, move: Move) -> int:
    """Material won or lost by the full sequence of captures on the move's target square.

    Plays out the exchange, each side always recapturing with its least valuable piece,
    and lets either side stop when continuing would be worse than standing still.
    """
    origin = move & 0x3F
    target = (move >> 6) & 0x3F
    flags = move >> 12

    occupied = pos.occupied_all ^ SQUARE_BB[origin]
    if flags == EP_CAPTURE:
        captured_value = VALUE[PAWN]
        victim_square = target - 8 if pos.side_to_move == 0 else target + 8
        occupied ^= SQUARE_BB[victim_square]
    else:
        victim = pos.piece_on[target]
        captured_value = 0 if victim == NO_PIECE else VALUE[victim % PIECE_TYPE_NB]

    gains = [captured_value]
    on_square = VALUE[pos.piece_on[origin] % PIECE_TYPE_NB]
    side = pos.side_to_move ^ 1
    depth = 0

    while True:
        attacker = _least_valuable_attacker(pos, target, side, occupied)
        if attacker is None:
            break
        square, piece_type = attacker
        occupied ^= SQUARE_BB[square]
        depth += 1
        gains.append(on_square - gains[depth - 1])
        on_square = VALUE[piece_type]
        side ^= 1
        # Once this side cannot come out ahead even by winning the piece, it stops.
        if max(-gains[depth - 1], gains[depth]) < 0:
            break

    while depth > 0:
        gains[depth - 1] = -max(-gains[depth - 1], gains[depth])
        depth -= 1
    return gains[0]


def _least_valuable_attacker(
    pos: Position, target: Square, side: int, occupied: int
) -> tuple[Square, int] | None:
    """Cheapest piece of ``side`` still able to capture on ``target``.

    Recomputed against the current occupancy each time, which is how x-ray attackers
    behind a piece that has just moved are picked up.
    """
    their = pos.pieces[side]
    pawns = PAWN_ATTACKS[side ^ 1][target] & their[PAWN] & occupied
    if pawns:
        return (pawns & -pawns).bit_length() - 1, PAWN
    knights = KNIGHT_ATTACKS[target] & their[KNIGHT] & occupied
    if knights:
        return (knights & -knights).bit_length() - 1, KNIGHT

    diagonal = bishop_attacks(target, occupied)
    bishops = diagonal & their[BISHOP] & occupied
    if bishops:
        return (bishops & -bishops).bit_length() - 1, BISHOP

    straight = rook_attacks(target, occupied)
    rooks = straight & their[ROOK] & occupied
    if rooks:
        return (rooks & -rooks).bit_length() - 1, ROOK

    queens = (diagonal | straight) & their[QUEEN] & occupied
    if queens:
        return (queens & -queens).bit_length() - 1, QUEEN

    kings = KING_ATTACKS[target] & their[KING] & occupied
    if kings:
        return (kings & -kings).bit_length() - 1, KING
    return None


class OrderingTables:
    """Killer and history heuristics, persisted across the whole search."""

    __slots__ = ("history", "killers")

    def __init__(self) -> None:
        self.killers: list[list[Move]] = [[0, 0] for _ in range(MAX_KILLER_PLY)]
        self.history: list[list[int]] = [[0] * 4096, [0] * 4096]

    def clear(self) -> None:
        for pair in self.killers:
            pair[0] = pair[1] = 0
        for table in self.history:
            for index in range(4096):
                table[index] = 0

    def clear_killers(self, ply: int) -> None:
        """Killers from a deeper ply belong to a different position; drop them."""
        if ply < MAX_KILLER_PLY:
            self.killers[ply][0] = self.killers[ply][1] = 0

    def record_cutoff(self, pos: Position, move: Move, depth: int, ply: int) -> None:
        """Remember a quiet move that caused a beta cutoff."""
        if ply < MAX_KILLER_PLY:
            killers = self.killers[ply]
            if killers[0] != move:
                killers[1] = killers[0]
                killers[0] = move

        table = self.history[pos.side_to_move]
        index = (move & 0x3F) * 64 + ((move >> 6) & 0x3F)
        table[index] += depth * depth
        if table[index] > _HISTORY_MAX:
            for i in range(4096):
                table[i] >>= 1

    def score(self, pos: Position, move: Move, ply: int, tt_move: Move) -> int:
        if move == tt_move:
            return _TT_MOVE

        flags = move >> 12
        if flags & PROMOTION_BIT:
            return _PROMOTION + VALUE[KNIGHT + (flags & 3)]

        if flags & CAPTURE_BIT:
            if flags == EP_CAPTURE:
                return _GOOD_CAPTURE + VALUE[PAWN] * 16
            victim = pos.piece_on[(move >> 6) & 0x3F] % PIECE_TYPE_NB
            attacker = pos.piece_on[move & 0x3F] % PIECE_TYPE_NB
            order = VALUE[victim] * 16 - VALUE[attacker]
            # Only pay for an exchange evaluation when the capture looks unfavourable.
            if VALUE[victim] >= VALUE[attacker] or see(pos, move) >= 0:
                return _GOOD_CAPTURE + order
            return _BAD_CAPTURE + order

        if ply < MAX_KILLER_PLY:
            killers = self.killers[ply]
            if move == killers[0]:
                return _KILLER + 1
            if move == killers[1]:
                return _KILLER

        index = (move & 0x3F) * 64 + ((move >> 6) & 0x3F)
        return self.history[pos.side_to_move][index]
