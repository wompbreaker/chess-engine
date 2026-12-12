"""Engine-versus-engine play, for measuring whether a change actually helps.

Tactical suites and node counts say whether the search is working. Only games say
whether it is *stronger*. Two configurations play each other from randomised openings,
each opening twice with colours reversed so that an unbalanced start helps both sides
equally.

The same machinery produces labelled positions for evaluation tuning: a position plus
the eventual result of the game it came from is exactly what Texel tuning fits against.
"""

from __future__ import annotations

import random
from collections.abc import Callable
from dataclasses import dataclass, field

from .board import Position
from .eval import ClassicalEvaluator
from .eval.classical import is_insufficient_material
from .eval.terms import Weights
from .movegen import generate_legal
from .search import Searcher, SearchLimits
from .stats import MatchResult
from .types import BLACK, WHITE, Color, Move

#: Games longer than this are adjudicated as drawn.
MAX_PLIES = 250

WHITE_WIN = 1.0
DRAW = 0.5
BLACK_WIN = 0.0


@dataclass
class PlayerConfig:
    """One side of a match: a weight set plus the limits it searches under."""

    name: str = "engine"
    limits: SearchLimits = field(default_factory=lambda: SearchLimits(depth=3))
    weights: Weights | None = None
    hash_mb: int = 4

    def build(self) -> Searcher:
        """A fresh searcher, so no state leaks between games."""
        return Searcher(ClassicalEvaluator(self.weights), hash_mb=self.hash_mb)


@dataclass
class GameRecord:
    """Outcome of one game. ``result`` is white-relative."""

    result: float
    plies: int
    reason: str
    positions: list[str] = field(default_factory=list)


def _is_threefold(pos: Position) -> bool:
    """Real games need an actual threefold, not the search's single-repetition rule."""
    key = pos.key
    seen = 1
    history = pos.history
    oldest = max(0, len(history) - pos.halfmove_clock)
    for index in range(len(history) - 2, oldest - 1, -2):
        if history[index].key == key:
            seen += 1
            if seen >= 3:
                return True
    return False


def _terminal(pos: Position) -> tuple[float, str] | None:
    if not generate_legal(pos):
        if pos.in_check():
            return (BLACK_WIN if pos.side_to_move == WHITE else WHITE_WIN, "checkmate")
        return (DRAW, "stalemate")
    if pos.halfmove_clock >= 100:
        return (DRAW, "fifty-move")
    if _is_threefold(pos):
        return (DRAW, "repetition")
    if is_insufficient_material(pos):
        return (DRAW, "insufficient material")
    return None


def random_opening(rng: random.Random, plies: int) -> list[Move]:
    """A short random sequence, so every game in a match is different."""
    pos = Position()
    moves = []
    for _ in range(plies):
        legal = generate_legal(pos)
        if not legal or _terminal(pos) is not None:
            break
        move = rng.choice(legal)
        pos.make_move(move)
        moves.append(move)
    return moves


def play_game(
    white: PlayerConfig,
    black: PlayerConfig,
    opening: list[Move] | None = None,
    max_plies: int = MAX_PLIES,
    record_positions: bool = False,
) -> GameRecord:
    """Play one game to a result, starting with the ``opening`` moves."""
    pos = Position()
    searchers = {WHITE: white.build(), BLACK: black.build()}
    limits = {WHITE: white.limits, BLACK: black.limits}

    for move in opening or []:
        pos.make_move(move)

    positions: list[str] = []
    plies = 0
    while plies < max_plies:
        outcome = _terminal(pos)
        if outcome is not None:
            return GameRecord(outcome[0], plies, outcome[1], positions)

        side: Color = pos.side_to_move
        result = searchers[side].search(pos, limits[side])
        if result.best_move == 0:
            break
        # Positions are recorded before the move, so the label is the game's result.
        if record_positions and not pos.in_check():
            positions.append(pos.fen())
        pos.make_move(result.best_move)
        plies += 1

    outcome = _terminal(pos)
    if outcome is not None:
        return GameRecord(outcome[0], plies, outcome[1], positions)
    return GameRecord(DRAW, plies, "adjudicated", positions)


def run_match(  # noqa: PLR0913, PLR0917
    challenger: PlayerConfig,
    baseline: PlayerConfig,
    game_pairs: int = 10,
    seed: int = 0,
    opening_plies: int = 4,
    max_plies: int = MAX_PLIES,
    record_positions: bool = False,
    on_pair: Callable[[MatchResult], bool] | None = None,
) -> tuple[MatchResult, list[str]]:
    """Play ``game_pairs`` openings twice each, colours reversed.

    Results are reported from the challenger's point of view. ``on_pair`` is called with
    the running result after each pair; returning ``True`` ends the match early.
    """
    rng = random.Random(seed)
    wins = losses = draws = 0
    collected: list[str] = []

    for _ in range(game_pairs):
        opening = random_opening(rng, opening_plies)
        for challenger_is_white in (True, False):
            if challenger_is_white:
                game = play_game(challenger, baseline, opening, max_plies, record_positions)
                score = game.result
            else:
                game = play_game(baseline, challenger, opening, max_plies, record_positions)
                score = 1.0 - game.result

            if score == WHITE_WIN:
                wins += 1
            elif score == BLACK_WIN:
                losses += 1
            else:
                draws += 1

            if record_positions:
                # Labels are white-relative, which is what the tuner's sigmoid expects.
                collected.extend(f"{fen} {game.result}" for fen in game.positions)

        if on_pair is not None and on_pair(MatchResult(wins, losses, draws)):
            break

    return MatchResult(wins, losses, draws), collected
