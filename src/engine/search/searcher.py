"""Negamax search with alpha-beta pruning.

Negamax is minimax written once rather than twice, using the fact that a position's
value to one side is the negation of its value to the other. Alpha-beta prunes branches
that cannot affect the result: identical answers to plain minimax, far fewer nodes.

Alpha-beta's effectiveness depends almost entirely on move ordering, so even this first
version orders the previous iteration's principal variation first, then captures by
most-valuable-victim. Phase 6 replaces that with a transposition table, killers and
history.

The search is **fail-soft**: it returns the best score it actually found rather than
clamping to the alpha-beta window, which gives later phases more information to work
with.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from ..board import Position
from ..eval import Evaluator
from ..eval.classical import is_insufficient_material
from ..eval.terms import PIECE_VALUE
from ..move import CAPTURE_BIT, EP_CAPTURE, PROMOTION_BIT
from ..movegen import generate_pseudo_legal, generate_pseudo_legal_captures
from ..types import KNIGHT, PIECE_TYPE_NB, Move
from .time_manager import SearchLimits, TimeManager

#: Comfortably beyond any real score, but small enough to negate without overflow worries.
INFINITY = 32_000
#: A forced mate. Scores are adjusted by distance so a faster mate is preferred.
MATE = 31_000
#: Hard ceiling on search ply, which also bounds Python's recursion depth here.
MAX_PLY = 128
MATE_IN_MAX_PLY = MATE - MAX_PLY
DRAW = 0

#: Midgame values, used for capture ordering and delta pruning only.
_VALUE = tuple(PIECE_VALUE[pt][0] for pt in range(PIECE_TYPE_NB))

#: Ordering bands, kept far apart so the categories never interleave.
_PV_BONUS = 1_000_000
_PROMO_BONUS = 900_000
_CAPTURE_BONUS = 800_000

#: A capture must plausibly get within this of alpha to be worth searching.
_DELTA_MARGIN = 200


class SearchAbortedError(Exception):
    """Raised internally when a limit is hit, to unwind out of the recursion."""


@dataclass
class SearchResult:
    best_move: Move = 0
    score: int = 0
    depth: int = 0
    seldepth: int = 0
    nodes: int = 0
    time: float = 0.0
    pv: list[Move] = field(default_factory=list)


def is_mate_score(score: int) -> bool:
    return abs(score) >= MATE_IN_MAX_PLY


def mate_distance_in_moves(score: int) -> int:
    """Signed mate distance in moves, as UCI's ``score mate`` expects."""
    plies = MATE - abs(score)
    moves = (plies + 1) // 2
    return moves if score > 0 else -moves


class Searcher:
    def __init__(self, evaluator: Evaluator) -> None:
        self.evaluator = evaluator
        self.nodes = 0
        self.seldepth = 0
        self.stopped = False
        self._time: TimeManager | None = None
        # One extra row so a node at the deepest ply can still read its child's length.
        self._pv: list[list[Move]] = [[0] * MAX_PLY for _ in range(MAX_PLY + 1)]
        self._pv_length: list[int] = [0] * (MAX_PLY + 1)
        self._previous_pv: list[Move] = []

    # --- Entry point ------------------------------------------------------

    def search(
        self,
        pos: Position,
        limits: SearchLimits,
        on_iteration: Callable[[SearchResult], None] | None = None,
    ) -> SearchResult:
        """Iterative deepening: search depth 1, then 2, and so on.

        Each iteration is cheap relative to the next, and the shallow result orders the
        deeper search well enough to more than pay for itself. It also means there is
        always a usable move available when time runs out.
        """
        self.nodes = 0
        self.stopped = False
        self._previous_pv = []
        self._time = TimeManager(limits, pos.side_to_move)

        result = SearchResult()
        root_moves = self._legal_root_moves(pos, limits)
        if not root_moves:
            result.score = -MATE if pos.in_check() else DRAW
            return result
        result.best_move = root_moves[0]

        for depth in range(1, MAX_PLY):
            if self.stopped or not self._time.should_start_iteration(depth):
                break
            self.seldepth = 0
            try:
                score = self._negamax(pos, depth, -INFINITY, INFINITY, 0)
            except SearchAbortedError:
                self.stopped = True
                break

            pv = self._collect_pv()
            if pv:
                result.best_move = pv[0]
                result.pv = pv
                self._previous_pv = pv
            result.score = score
            result.depth = depth
            result.seldepth = self.seldepth
            result.nodes = self.nodes
            result.time = self._time.elapsed()
            if on_iteration is not None:
                on_iteration(result)

            # A forced mate is already proven; searching deeper cannot improve on it.
            if is_mate_score(score) and depth >= MATE - abs(score):
                break

        result.nodes = self.nodes
        result.time = self._time.elapsed()
        return result

    # --- Core search ------------------------------------------------------

    def _negamax(self, pos: Position, depth: int, alpha: int, beta: int, ply: int) -> int:
        self._pv_length[ply] = 0

        if ply > 0:
            if self._is_draw(pos):
                return DRAW
            # Mate distance pruning: if a faster mate is already guaranteed somewhere
            # above, nothing in this subtree can matter.
            alpha = max(alpha, -MATE + ply)
            beta = min(beta, MATE - ply - 1)
            if alpha >= beta:
                return alpha

        if depth <= 0 or ply >= MAX_PLY - 1:
            return self._quiescence(pos, alpha, beta, ply)

        self._check_limits()
        self.nodes += 1

        us = pos.side_to_move
        them = us ^ 1
        moves = generate_pseudo_legal(pos)
        self._order(pos, moves, ply)

        best = -INFINITY
        legal = 0
        for move in moves:
            pos.make_move(move)
            if pos.is_attacked_by(pos.king_square(us), them):
                pos.unmake_move()
                continue
            legal += 1
            score = -self._negamax(pos, depth - 1, -beta, -alpha, ply + 1)
            pos.unmake_move()

            if score > best:
                best = score
                if score > alpha:
                    alpha = score
                    self._update_pv(ply, move)
                    if alpha >= beta:
                        break

        if legal == 0:
            return -MATE + ply if pos.in_check() else DRAW
        return best

    def _quiescence(self, pos: Position, alpha: int, beta: int, ply: int) -> int:
        """Search captures until the position is quiet.

        Without this the search stops in the middle of exchanges and believes whatever
        the static evaluation says about a half-finished trade, which makes the engine
        hang pieces constantly.
        """
        self._check_limits()
        self.nodes += 1
        self.seldepth = max(self.seldepth, ply)

        if ply > 0 and self._is_draw(pos):
            return DRAW
        if ply >= MAX_PLY - 1:
            return self.evaluator.evaluate(pos)

        us = pos.side_to_move
        them = us ^ 1
        in_check = pos.in_check()

        if in_check:
            # Standing pat while in check would assume the side to move can decline to
            # address it, so every evasion must be searched.
            best = -INFINITY
            moves = generate_pseudo_legal(pos)
        else:
            best = self.evaluator.evaluate(pos)
            if best >= beta:
                return best
            alpha = max(alpha, best)
            moves = generate_pseudo_legal_captures(pos)

        self._order(pos, moves, ply)

        legal = 0
        for move in moves:
            if not in_check and not self._worth_searching(pos, move, best, alpha):
                continue
            pos.make_move(move)
            if pos.is_attacked_by(pos.king_square(us), them):
                pos.unmake_move()
                continue
            legal += 1
            score = -self._quiescence(pos, -beta, -alpha, ply + 1)
            pos.unmake_move()

            if score > best:
                best = score
                if score > alpha:
                    alpha = score
                    if alpha >= beta:
                        break

        if in_check and legal == 0:
            return -MATE + ply
        return best

    def _worth_searching(self, pos: Position, move: Move, stand_pat: int, alpha: int) -> bool:
        """Delta pruning: skip captures that cannot plausibly reach alpha."""
        flags = move >> 12
        if flags & PROMOTION_BIT:
            return True
        target = (move >> 6) & 0x3F
        victim = pos.piece_on[target]
        gain = _VALUE[0] if flags == EP_CAPTURE else _VALUE[victim % PIECE_TYPE_NB]
        return stand_pat + gain + _DELTA_MARGIN >= alpha

    # --- Move ordering ----------------------------------------------------

    def _order(self, pos: Position, moves: list[Move], ply: int) -> None:
        pv_move = self._previous_pv[ply] if ply < len(self._previous_pv) else 0
        piece_on = pos.piece_on

        def score(move: Move) -> int:
            if move == pv_move:
                return _PV_BONUS
            flags = move >> 12
            if flags & PROMOTION_BIT:
                return _PROMO_BONUS + _VALUE[KNIGHT + (flags & 3)]
            if flags & CAPTURE_BIT:
                if flags == EP_CAPTURE:
                    victim = attacker = 0
                else:
                    victim = piece_on[(move >> 6) & 0x3F] % PIECE_TYPE_NB
                    attacker = piece_on[move & 0x3F] % PIECE_TYPE_NB
                # Most valuable victim, least valuable attacker.
                return _CAPTURE_BONUS + _VALUE[victim] * 16 - _VALUE[attacker]
            return 0

        moves.sort(key=score, reverse=True)

    # --- Draws ------------------------------------------------------------

    def _is_draw(self, pos: Position) -> bool:
        if pos.halfmove_clock >= 100:
            return True
        if is_insufficient_material(pos):
            return True
        return self._is_repetition(pos)

    @staticmethod
    def _is_repetition(pos: Position) -> bool:
        """A single repetition counts as a draw inside the search.

        Waiting for a threefold would let the search believe it can repeat once for
        free, which distorts the score of every line that contains a repetition.
        """
        key = pos.key
        history = pos.history
        # Only positions since the last irreversible move can possibly match, and only
        # every second ply has the same side to move.
        oldest = max(0, len(history) - pos.halfmove_clock)
        return any(history[index].key == key for index in range(len(history) - 2, oldest - 1, -2))

    # --- Principal variation ----------------------------------------------

    def _update_pv(self, ply: int, move: Move) -> None:
        self._pv[ply][0] = move
        length = self._pv_length[ply + 1]
        child = self._pv[ply + 1]
        row = self._pv[ply]
        for index in range(length):
            row[index + 1] = child[index]
        self._pv_length[ply] = length + 1

    def _collect_pv(self) -> list[Move]:
        return [self._pv[0][index] for index in range(self._pv_length[0])]

    # --- Limits -----------------------------------------------------------

    def _legal_root_moves(self, pos: Position, limits: SearchLimits) -> list[Move]:
        us = pos.side_to_move
        them = us ^ 1
        moves = []
        for move in generate_pseudo_legal(pos):
            pos.make_move(move)
            if not pos.is_attacked_by(pos.king_square(us), them):
                moves.append(move)
            pos.unmake_move()
        if limits.searchmoves:
            allowed = set(limits.searchmoves)
            moves = [m for m in moves if m in allowed] or moves
        return moves

    def _check_limits(self) -> None:
        # Checking the clock costs a syscall, so only do it occasionally.
        if self.nodes & 2047:
            return
        if self.stopped:
            raise SearchAbortedError
        assert self._time is not None
        if self._time.max_nodes is not None and self.nodes >= self._time.max_nodes:
            raise SearchAbortedError
        if self._time.should_stop():
            raise SearchAbortedError
