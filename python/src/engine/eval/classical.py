"""Classical hand-written evaluation.

The score is built as a ``(midgame, endgame)`` pair and interpolated by game phase at
the end. Holding both until the last moment is what lets one term say "this is good now
but irrelevant later" — a king wants pawns in front of it in the middlegame and wants to
be in the centre in the endgame, and tapering expresses that directly.

Everything is computed from White's point of view and negated at the end if Black is to
move, because the search requires side-to-move-relative scores.
"""

from __future__ import annotations

from ..attacks import (
    KING_ATTACKS,
    KNIGHT_ATTACKS,
    bishop_attacks,
    pawn_attacks_bb,
    queen_attacks,
    rook_attacks,
)
from ..bitboard import (
    ADJACENT_FILES_BB,
    FILE_BB,
    FORWARD_FILE_BB,
    FORWARD_RANKS_BB,
    KING_ZONE_BB,
    PASSED_PAWN_MASK,
)
from ..board import Position
from ..types import (
    BISHOP,
    BLACK,
    KNIGHT,
    PAWN,
    PIECE_TYPE_NB,
    QUEEN,
    ROOK,
    WHITE,
    Bitboard,
    Color,
    Move,
    Square,
    relative_rank,
)
from .psqt import PSQT
from .terms import (
    DEFAULT_WEIGHTS,
    KING_ATTACK_SCALE,
    KING_ATTACKER_WEIGHT,
    KING_OPEN_FILE,
    KING_SHIELD_ADVANCED,
    KING_SHIELD_MISSING,
    MOBILITY,
    PHASE_WEIGHT,
    TOTAL_PHASE,
    Weights,
)

#: Beyond this the pawn cache is cleared wholesale; a plain dict with a cap is enough
#: until the search starts hammering it in phase 5.
_PAWN_CACHE_LIMIT = 1 << 16


def is_insufficient_material(pos: Position) -> bool:
    """Positions neither side can possibly win, which are draws regardless of score."""
    white, black = pos.pieces[WHITE], pos.pieces[BLACK]
    if white[PAWN] or black[PAWN] or white[ROOK] or black[ROOK]:
        return False
    if white[QUEEN] or black[QUEEN]:
        return False

    white_minors = white[KNIGHT].bit_count() + white[BISHOP].bit_count()
    black_minors = black[KNIGHT].bit_count() + black[BISHOP].bit_count()
    if white_minors <= 1 and black_minors <= 1:
        return True
    # Two knights alone cannot force mate against a bare king.
    if white_minors == 2 and white[KNIGHT].bit_count() == 2 and black_minors == 0:
        return True
    return black_minors == 2 and black[KNIGHT].bit_count() == 2 and white_minors == 0


class ClassicalEvaluator:
    """Implements :class:`~engine.eval.Evaluator` with hand-written terms."""

    def __init__(self, weights: Weights | None = None) -> None:
        self.weights = weights if weights is not None else DEFAULT_WEIGHTS
        self._pawn_cache: dict[int, tuple[int, int]] = {}

    # --- Evaluator protocol ----------------------------------------------

    def reset(self, pos: Position) -> None:
        self._pawn_cache.clear()

    def on_make(self, pos: Position, move: Move) -> None:
        """No cached per-position state, so nothing to update."""

    def on_unmake(self, pos: Position, move: Move) -> None:
        """No cached per-position state, so nothing to update."""

    def evaluate(self, pos: Position) -> int:
        if is_insufficient_material(pos):
            return 0

        midgame = 0
        endgame = 0
        phase = 0

        for color in (WHITE, BLACK):
            sign = 1 if color == WHITE else -1
            mg, eg, side_phase = self._evaluate_pieces(pos, color)
            midgame += sign * mg
            endgame += sign * eg
            phase += side_phase

            mg, eg = self._evaluate_king_safety(pos, color)
            midgame += sign * mg
            endgame += sign * eg

        mg, eg = self._pawn_structure(pos)
        midgame += mg
        endgame += eg

        phase = min(phase, TOTAL_PHASE)
        score = _taper(midgame, endgame, phase)
        return (score if pos.side_to_move == WHITE else -score) + self.weights.tempo

    # --- Piece terms ------------------------------------------------------

    def _evaluate_pieces(self, pos: Position, us: Color) -> tuple[int, int, int]:
        them = us ^ 1
        ours = pos.pieces[us]
        theirs = pos.pieces[them]
        occupied = pos.occupied_all
        flip = 0 if us == WHITE else 56

        midgame = 0
        endgame = 0
        phase = 0
        weights = self.weights

        # Squares attacked by enemy pawns are not real mobility: a piece there can be
        # chased off for free.
        their_pawn_attacks = pawn_attacks_bb(them, theirs[PAWN])
        mobility_area = ~(pos.occupied[us] | their_pawn_attacks) & 0xFFFF_FFFF_FFFF_FFFF
        our_pawn_attacks = pawn_attacks_bb(us, ours[PAWN])

        for piece_type in range(PIECE_TYPE_NB):
            bb = ours[piece_type]
            if not bb:
                continue
            value_mg, value_eg = weights.piece_value[piece_type]
            table = PSQT[piece_type]
            mobility_table = MOBILITY[piece_type]

            while bb:
                low = bb & -bb
                square = low.bit_length() - 1
                bb ^= low
                phase += PHASE_WEIGHT[piece_type]

                midgame += value_mg
                endgame += value_eg
                psqt_mg, psqt_eg = table[square ^ flip]
                midgame += psqt_mg
                endgame += psqt_eg

                if mobility_table is not None:
                    attacks = _attacks(piece_type, square, occupied)
                    count = (attacks & mobility_area).bit_count()
                    mob_mg, mob_eg = mobility_table[min(count, len(mobility_table) - 1)]
                    midgame += mob_mg
                    endgame += mob_eg

                if piece_type in (KNIGHT, BISHOP) and self._is_outpost(
                    pos, us, square, our_pawn_attacks
                ):
                    bonus = (
                        weights.knight_outpost if piece_type == KNIGHT else weights.bishop_outpost
                    )
                    midgame += bonus[0]
                    endgame += bonus[1]

                if piece_type == ROOK:
                    mg, eg = self._rook_file(pos, us, square)
                    midgame += mg
                    endgame += eg
                    if relative_rank(us, square) == 6:
                        midgame += weights.rook_on_seventh[0]
                        endgame += weights.rook_on_seventh[1]

        if ours[BISHOP].bit_count() >= 2:
            midgame += weights.bishop_pair[0]
            endgame += weights.bishop_pair[1]

        return midgame, endgame, phase

    def _is_outpost(
        self, pos: Position, us: Color, square: Square, our_pawn_attacks: Bitboard
    ) -> bool:
        """A minor piece defended by a pawn on a square no enemy pawn can attack."""
        rank = relative_rank(us, square)
        if not 3 <= rank <= 5:
            return False
        if not our_pawn_attacks >> square & 1:
            return False
        ahead = FORWARD_RANKS_BB[us][square] & ADJACENT_FILES_BB[square & 7]
        return not ahead & pos.pieces[us ^ 1][PAWN]

    def _rook_file(self, pos: Position, us: Color, square: Square) -> tuple[int, int]:
        file_bb = FILE_BB[square & 7]
        if not file_bb & pos.pieces[us][PAWN]:
            if not file_bb & pos.pieces[us ^ 1][PAWN]:
                return self.weights.rook_open_file
            return self.weights.rook_semi_open_file
        return 0, 0

    # --- Pawn structure ---------------------------------------------------

    def _pawn_structure(self, pos: Position) -> tuple[int, int]:
        """White-relative pawn score, cached by the pawn-only Zobrist key.

        Pawn structure changes rarely compared to piece placement, so the same answer is
        wanted over and over during a search.
        """
        cached = self._pawn_cache.get(pos.pawn_key)
        if cached is not None:
            return cached

        midgame = 0
        endgame = 0
        for color in (WHITE, BLACK):
            sign = 1 if color == WHITE else -1
            mg, eg = self._pawns_for(pos, color)
            midgame += sign * mg
            endgame += sign * eg

        if len(self._pawn_cache) >= _PAWN_CACHE_LIMIT:
            self._pawn_cache.clear()
        result = (midgame, endgame)
        self._pawn_cache[pos.pawn_key] = result
        return result

    def _pawns_for(self, pos: Position, us: Color) -> tuple[int, int]:
        them = us ^ 1
        pawns = pos.pieces[us][PAWN]
        their_pawns = pos.pieces[them][PAWN]
        their_pawn_attacks = pawn_attacks_bb(them, their_pawns)
        our_pawn_attacks = pawn_attacks_bb(us, pawns)
        forward = 8 if us == WHITE else -8

        midgame = 0
        endgame = 0
        weights = self.weights
        bb = pawns
        while bb:
            low = bb & -bb
            square = low.bit_length() - 1
            bb ^= low
            file = square & 7
            adjacent = ADJACENT_FILES_BB[file]

            if not pawns & adjacent:
                midgame += weights.isolated_pawn[0]
                endgame += weights.isolated_pawn[1]
            else:
                # Backward: every friendly pawn on an adjacent file is already further
                # advanced, so none can defend this one, and an enemy pawn covers the
                # square it would advance to.
                support = pawns & adjacent & ~FORWARD_RANKS_BB[us][square] & 0xFFFF_FFFF_FFFF_FFFF
                if not support and their_pawn_attacks >> (square + forward) & 1:
                    midgame += weights.backward_pawn[0]
                    endgame += weights.backward_pawn[1]

            if FORWARD_FILE_BB[us][square] & pawns:
                midgame += weights.doubled_pawn[0]
                endgame += weights.doubled_pawn[1]

            if not PASSED_PAWN_MASK[us][square] & their_pawns:
                rank = relative_rank(us, square)
                midgame += weights.passed_pawn[rank][0]
                endgame += weights.passed_pawn[rank][1]
                if our_pawn_attacks >> square & 1:
                    midgame += weights.protected_passer[0]
                    endgame += weights.protected_passer[1]

        return midgame, endgame

    # --- King safety ------------------------------------------------------

    def _evaluate_king_safety(self, pos: Position, us: Color) -> tuple[int, int]:
        them = us ^ 1
        king = pos.king_square(us)
        midgame, endgame = self._pawn_shield(pos, us, king)
        midgame += self._king_attackers(pos, them, king)
        return midgame, endgame

    def _pawn_shield(self, pos: Position, us: Color, king: Square) -> tuple[int, int]:
        pawns = pos.pieces[us][PAWN]
        their_pawns = pos.pieces[us ^ 1][PAWN]
        king_file = king & 7
        king_rank = relative_rank(us, king)

        midgame = 0
        for file in range(max(0, king_file - 1), min(7, king_file + 1) + 1):
            file_pawns = pawns & FILE_BB[file]
            if not file_pawns:
                midgame += KING_SHIELD_MISSING[0]
                if not their_pawns & FILE_BB[file]:
                    midgame += KING_OPEN_FILE[0]
                continue
            # Distance from the king to its nearest pawn on this file.
            ranks = [relative_rank(us, sq) for sq in _squares(file_pawns)]
            ahead = [r for r in ranks if r > king_rank]
            if not ahead:
                midgame += KING_SHIELD_MISSING[0]
                continue
            # A pawn directly in front shelters the king; further away helps much less.
            distance = min(ahead) - king_rank
            if distance == 2:
                midgame += KING_SHIELD_ADVANCED[0]
            elif distance >= 3:
                midgame += KING_SHIELD_MISSING[0]
        return midgame, 0

    def _king_attackers(self, pos: Position, them: Color, king: Square) -> int:
        """Penalty scaled by how many enemy pieces bear on the squares around the king."""
        zone = KING_ZONE_BB[king]
        occupied = pos.occupied_all
        theirs = pos.pieces[them]

        weight = 0
        attackers = 0
        for piece_type in (KNIGHT, BISHOP, ROOK, QUEEN):
            bb = theirs[piece_type]
            while bb:
                low = bb & -bb
                square = low.bit_length() - 1
                bb ^= low
                hits = (_attacks(piece_type, square, occupied) & zone).bit_count()
                if hits:
                    attackers += 1
                    weight += KING_ATTACKER_WEIGHT[piece_type] * hits

        if attackers < 2:
            return 0  # a single attacker is never a real threat
        scale = KING_ATTACK_SCALE[min(attackers, len(KING_ATTACK_SCALE) - 1)]
        return -(weight * scale) // 100 // 8


def _taper(midgame: int, endgame: int, phase: int) -> int:
    """Interpolate between the two scores by game phase.

    Truncates toward zero rather than using ``//``, which floors toward negative
    infinity and would make the result for a position differ by one from the negation of
    the result for its mirror.
    """
    total = midgame * phase + endgame * (TOTAL_PHASE - phase)
    magnitude = abs(total) // TOTAL_PHASE
    return magnitude if total >= 0 else -magnitude


def _attacks(piece_type: int, square: Square, occupied: Bitboard) -> Bitboard:
    if piece_type == KNIGHT:
        return KNIGHT_ATTACKS[square]
    if piece_type == BISHOP:
        return bishop_attacks(square, occupied)
    if piece_type == ROOK:
        return rook_attacks(square, occupied)
    if piece_type == QUEEN:
        return queen_attacks(square, occupied)
    return KING_ATTACKS[square]


def _squares(bb: Bitboard) -> list[Square]:
    out = []
    while bb:
        low = bb & -bb
        out.append(low.bit_length() - 1)
        bb ^= low
    return out
