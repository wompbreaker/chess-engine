"""Evaluation: scoring a position without searching.

:class:`Evaluator` is the interface the search depends on. Nothing in the search may
import a concrete evaluator, which is what lets an NNUE network replace the classical
evaluation later without the search noticing.

Scores are in centipawns from the **side to move's** point of view: positive means the
player about to move is better. Search assumes this convention everywhere.
"""

from typing import Protocol, runtime_checkable

from ..board import Position
from ..types import Move


@runtime_checkable
class Evaluator(Protocol):
    """What the search requires of an evaluation function."""

    def evaluate(self, pos: Position) -> int:
        """Score ``pos`` in centipawns, relative to the side to move."""
        ...

    def reset(self, pos: Position) -> None:
        """Discard any cached state and resynchronise with ``pos``."""
        ...

    def on_make(self, pos: Position, move: Move) -> None:
        """Called after a move is made. No-op for evaluations without cached state.

        Phase 9 refines this into piece-level add/remove/move deltas, which is what an
        NNUE accumulator needs to update incrementally instead of recomputing.
        """
        ...

    def on_unmake(self, pos: Position, move: Move) -> None:
        """Called after a move is unmade."""
        ...


from .classical import ClassicalEvaluator  # noqa: E402

__all__ = ["ClassicalEvaluator", "Evaluator"]
