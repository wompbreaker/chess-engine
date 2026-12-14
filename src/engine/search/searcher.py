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

import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from math import log

from ..board import Position
from ..eval import Evaluator
from ..eval.classical import is_insufficient_material
from ..eval.terms import PIECE_VALUE
from ..move import CAPTURE_BIT, EP_CAPTURE, MOVE_NONE, PROMOTION_BIT
from ..movegen import generate_pseudo_legal, generate_pseudo_legal_captures
from ..types import BISHOP, KNIGHT, PIECE_TYPE_NB, QUEEN, ROOK, Move
from .ordering import OrderingTables, see
from .time_manager import SearchLimits, TimeManager
from .tt import EXACT, LOWER, UPPER, TranspositionTable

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


def _build_reductions() -> list[list[int]]:
    """How much to shave off a late quiet move, by depth and move number.

    Logarithmic in both: reduce more as the tree gets deeper and as a move appears later
    in an ordering that is usually right about which moves matter.
    """
    table = [[0] * 64 for _ in range(64)]
    for depth in range(1, 64):
        for number in range(1, 64):
            table[depth][number] = int(0.75 + log(depth) * log(number) / 2.25)
    return table


_REDUCTION = _build_reductions()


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
    def __init__(self, evaluator: Evaluator, hash_mb: int = 16) -> None:
        self.evaluator = evaluator
        self.tt = TranspositionTable(hash_mb)
        self.ordering = OrderingTables()
        self.nodes = 0
        self.seldepth = 0
        self._stop = threading.Event()
        self._ponderhit = threading.Event()
        self._max_nodes: int | None = None
        self._time: TimeManager | None = None
        # One extra row so a node at the deepest ply can still read its child's length.
        self._pv: list[list[Move]] = [[0] * MAX_PLY for _ in range(MAX_PLY + 1)]
        self._pv_length: list[int] = [0] * (MAX_PLY + 1)
        self._root_moves: list[Move] = []

    @property
    def stopped(self) -> bool:
        return self._stop.is_set()

    @stopped.setter
    def stopped(self, value: bool) -> None:
        if value:
            self._stop.set()
        else:
            self._stop.clear()

    # --- Entry point ------------------------------------------------------

    def search(
        self,
        pos: Position,
        limits: SearchLimits,
        on_iteration: Callable[[SearchResult], None] | None = None,
        stop_event: threading.Event | None = None,
        ponderhit_event: threading.Event | None = None,
    ) -> SearchResult:
        """Iterative deepening: search depth 1, then 2, and so on.

        Each iteration is cheap relative to the next, and the shallow result orders the
        deeper search well enough to more than pay for itself. It also means there is
        always a usable move available when time runs out.

        ``stop_event`` and ``ponderhit_event`` belong to the caller and are only ever
        read here, never set. A threaded caller must create them before starting the
        worker, so a signal sent before the search begins is not lost. Without them,
        fresh events are used.

        Hitting a node or time limit aborts mid-tree. The position and the evaluator
        are unwound back to the root before returning, so the caller gets ``pos`` back
        exactly as it passed it in.
        """
        self._stop = stop_event if stop_event is not None else threading.Event()
        self._ponderhit = ponderhit_event if ponderhit_event is not None else threading.Event()
        self.nodes = 0
        self.tt.new_search()
        self.evaluator.reset(pos)
        self._time = TimeManager(limits, pos.side_to_move, self._ponderhit)
        self._max_nodes = limits.nodes
        root_ply = len(pos.history)

        result = SearchResult()
        root_moves = self._legal_root_moves(pos, limits)
        if not root_moves:
            result.score = -MATE if pos.in_check() else DRAW
            return result
        self._root_moves = root_moves
        result.best_move = root_moves[0]

        for depth in range(1, MAX_PLY):
            if self.stopped or not self._time.should_start_iteration(depth):
                break
            self.seldepth = 0
            try:
                score = self._negamax(pos, depth, -INFINITY, INFINITY, 0)
            except SearchAbortedError:
                self._unwind_to(pos, root_ply)
                break

            pv = self._collect_pv()
            if pv:
                result.best_move = pv[0]
                result.pv = pv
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
            # With one legal move there is nothing to decide: depth 1 gives a score and a
            # ponder move, and the clock is better saved. A depth, node or infinite
            # search still runs to its limit.
            if len(root_moves) == 1 and self._time.has_deadline():
                break

        result.nodes = self.nodes
        result.time = self._time.elapsed()
        return result

    def ponderhit(self) -> None:
        """Called when the opponent plays the move being pondered on."""
        self._ponderhit.set()

    # --- Core search ------------------------------------------------------

    def _negamax(self, pos: Position, depth: int, alpha: int, beta: int, ply: int) -> int:
        self._pv_length[ply] = 0
        is_pv = beta - alpha > 1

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

        tt_move = 0
        entry = self.tt.probe(pos.key, ply)
        if entry is not None:
            tt_depth, tt_score, tt_bound, tt_move = entry
            # Outside the principal variation a shallower window is good enough, but a PV
            # node needs an exact value or the PV itself becomes unreliable.
            if not is_pv and ply > 0 and tt_depth >= depth:
                if tt_bound == EXACT:
                    return tt_score
                if tt_bound == LOWER and tt_score >= beta:
                    return tt_score
                if tt_bound == UPPER and tt_score <= alpha:
                    return tt_score

        us = pos.side_to_move
        them = us ^ 1
        in_check = pos.in_check()

        if self._can_use_null_move(pos, depth, beta, ply, is_pv, in_check):
            reduction = 2 + depth // 6
            pos.make_null_move()
            score = -self._negamax(pos, depth - 1 - reduction, -beta, -beta + 1, ply + 1)
            pos.unmake_null_move()
            if score >= beta:
                # Verified only loosely: a mate score here may be an artefact of the pass.
                return beta if is_mate_score(score) else score

        self.ordering.clear_killers(ply + 2)
        # At the root the move list is fixed up front, which is also how `searchmoves`
        # restricts the search.
        moves = self._root_moves if ply == 0 else generate_pseudo_legal(pos)
        moves.sort(key=lambda m: self.ordering.score(pos, m, ply, tt_move), reverse=True)

        best = -INFINITY
        best_move = 0
        legal = 0
        quiets_tried = 0
        original_alpha = alpha

        for move in moves:
            self._make(pos, move)
            if pos.is_attacked_by(pos.king_square(us), them):
                self._unmake(pos, move)
                continue
            legal += 1
            is_quiet = not (move >> 12) & (CAPTURE_BIT | PROMOTION_BIT)

            if legal == 1:
                score = -self._negamax(pos, depth - 1, -beta, -alpha, ply + 1)
            else:
                reduction = 0
                if is_quiet and depth >= 3 and not in_check and quiets_tried >= 3:
                    reduction = _REDUCTION[min(depth, 63)][min(quiets_tried, 63)]
                    if is_pv:
                        reduction -= 1
                    reduction = max(0, min(reduction, depth - 2))

                # Null window first: most moves only need to be shown to be no better
                # than the one already found.
                score = -self._negamax(pos, depth - 1 - reduction, -alpha - 1, -alpha, ply + 1)
                if reduction and score > alpha:
                    score = -self._negamax(pos, depth - 1, -alpha - 1, -alpha, ply + 1)
                if alpha < score < beta:
                    score = -self._negamax(pos, depth - 1, -beta, -alpha, ply + 1)

            self._unmake(pos, move)
            if is_quiet:
                quiets_tried += 1

            if score > best:
                best = score
                best_move = move
                if score > alpha:
                    alpha = score
                    self._update_pv(ply, move)
                    if alpha >= beta:
                        if is_quiet:
                            self.ordering.record_cutoff(pos, move, depth, ply)
                        break

        if legal == 0:
            return -MATE + ply if in_check else DRAW

        if best >= beta:
            bound = LOWER
        elif alpha > original_alpha:
            bound = EXACT
        else:
            bound = UPPER
        self.tt.store(pos.key, ply, depth, best, bound, best_move)
        return best

    def _can_use_null_move(
        self, pos: Position, depth: int, beta: int, ply: int, is_pv: bool, in_check: bool
    ) -> bool:
        """Whether giving the opponent a free move is a safe way to prove a cutoff.

        The idea is that passing is worse than any real move, so if the position still
        beats beta after passing, it is good enough to prune. That reasoning collapses in
        zugzwang, where every move makes things worse, which is why a side with only
        pawns and a king is excluded.
        """
        if is_pv or in_check or depth < 3 or ply == 0:
            return False
        if is_mate_score(beta):
            return False
        ours = pos.pieces[pos.side_to_move]
        return bool(ours[KNIGHT] | ours[BISHOP] | ours[ROOK] | ours[QUEEN])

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

        moves.sort(key=lambda m: self.ordering.score(pos, m, ply, 0), reverse=True)

        legal = 0
        for move in moves:
            if not in_check and not self._worth_searching(pos, move, best, alpha):
                continue
            self._make(pos, move)
            if pos.is_attacked_by(pos.king_square(us), them):
                self._unmake(pos, move)
                continue
            legal += 1
            score = -self._quiescence(pos, -beta, -alpha, ply + 1)
            self._unmake(pos, move)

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
        """Whether a quiescence capture can plausibly matter."""
        flags = move >> 12
        if flags & PROMOTION_BIT:
            return True
        target = (move >> 6) & 0x3F
        victim = pos.piece_on[target]
        gain = _VALUE[0] if flags == EP_CAPTURE else _VALUE[victim % PIECE_TYPE_NB]
        # Delta pruning: even winning this material would not reach alpha.
        if stand_pat + gain + _DELTA_MARGIN < alpha:
            return False
        # Captures that lose material on the exchange only make quiescence explode.
        attacker = _VALUE[pos.piece_on[move & 0x3F] % PIECE_TYPE_NB]
        return gain >= attacker or see(pos, move) >= 0

    # --- Making moves -----------------------------------------------------

    def _make(self, pos: Position, move: Move) -> None:
        """Make a move and tell the evaluator, so incremental state stays in step.

        Null moves deliberately bypass this: they move no pieces, and the evaluator
        already scores from the side to move's point of view.
        """
        pos.make_move(move)
        self.evaluator.on_make(pos, move)

    def _unmake(self, pos: Position, move: Move) -> None:
        pos.unmake_move()
        self.evaluator.on_unmake(pos, move)

    def _unwind_to(self, pos: Position, root_ply: int) -> None:
        """Take back everything an aborted search left on the board.

        An abort unwinds by exception, skipping every unmake between the node that hit
        the limit and the root. Undoing through the same helpers keeps the evaluator's
        hooks paired.
        """
        while len(pos.history) > root_ply:
            move = pos.history[-1].move
            if move == MOVE_NONE:
                pos.unmake_null_move()
            else:
                self._unmake(pos, move)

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
            self._make(pos, move)
            if not pos.is_attacked_by(pos.king_square(us), them):
                moves.append(move)
            self._unmake(pos, move)
        if limits.searchmoves:
            allowed = set(limits.searchmoves)
            moves = [m for m in moves if m in allowed] or moves
        return moves

    def _check_limits(self) -> None:
        # The node limit is a cheap compare, so it is exact. Checking the clock costs a
        # syscall, so that only happens occasionally.
        if self._max_nodes is not None and self.nodes >= self._max_nodes:
            raise SearchAbortedError
        if self.nodes & 2047:
            return
        if self.stopped:
            raise SearchAbortedError
        assert self._time is not None
        if self._time.should_stop():
            raise SearchAbortedError
