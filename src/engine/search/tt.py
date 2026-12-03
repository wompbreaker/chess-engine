"""Transposition table.

The same position is reached by many different move orders, so a cache keyed by the
Zobrist hash saves re-searching it. The stored move is at least as valuable as the
stored score: even when the entry is too shallow to use directly, trying its move first
makes alpha-beta prune far more.

Mate scores need care. A stored score of "mate in 3 from here" means different things at
different plies, so distances are converted to be relative to the node on store and back
to root-relative on probe.
"""

from __future__ import annotations

from ..types import Move

#: The stored score is the true value of the position.
EXACT = 0
#: A beta cutoff: the true value is at least the stored score.
LOWER = 1
#: No move beat alpha: the true value is at most the stored score.
UPPER = 2

#: Rough bytes per entry, used only to turn the Hash option into an entry count. Python
#: objects are far larger than this, so the real footprint is several times the setting.
_BYTES_PER_ENTRY = 32


class TranspositionTable:
    """Direct-mapped table with depth-preferred replacement."""

    __slots__ = ("_entries", "_generation", "_mask", "entries_used")

    def __init__(self, megabytes: int = 16) -> None:
        self._entries: list[tuple[int, int, int, int, Move, int] | None] = []
        self._mask = 0
        self._generation = 0
        self.entries_used = 0
        self.resize(megabytes)

    def resize(self, megabytes: int) -> None:
        count = max(1024, (megabytes * 1024 * 1024) // _BYTES_PER_ENTRY)
        size = 1 << (count.bit_length() - 1)  # round down to a power of two
        self._entries = [None] * size
        self._mask = size - 1
        self.entries_used = 0

    def clear(self) -> None:
        self._entries = [None] * (self._mask + 1)
        self._generation = 0
        self.entries_used = 0

    def new_search(self) -> None:
        """Age the table so this search's entries outrank the previous one's."""
        self._generation += 1

    def probe(self, key: int, ply: int) -> tuple[int, int, int, Move] | None:
        """Return ``(depth, score, bound, move)`` or ``None``."""
        entry = self._entries[key & self._mask]
        if entry is None or entry[0] != key:
            return None
        _, depth, score, bound, move, _ = entry
        return depth, _from_tt_score(score, ply), bound, move

    def store(self, key: int, ply: int, depth: int, score: int, bound: int, move: Move) -> None:
        index = key & self._mask
        existing = self._entries[index]

        if existing is None:
            self.entries_used += 1
        elif existing[0] == key:
            # A move is worth keeping even when the new search found none.
            if move == 0:
                move = existing[4]
            if depth < existing[1] and bound != EXACT:
                return
        elif existing[5] == self._generation and existing[1] > depth:
            return  # a deeper entry from this same search is worth more than this one

        self._entries[index] = (key, depth, _to_tt_score(score, ply), bound, move, self._generation)

    def hashfull(self) -> int:
        """Permille of the table in use, as UCI's ``hashfull`` expects."""
        size = self._mask + 1
        return min(1000, (self.entries_used * 1000) // size)


# Mate scores are stored relative to the node, not the root, so an entry stays correct
# wherever it is probed from.
_MATE = 31_000
_MATE_IN_MAX_PLY = _MATE - 128


def _to_tt_score(score: int, ply: int) -> int:
    if score >= _MATE_IN_MAX_PLY:
        return score + ply
    if score <= -_MATE_IN_MAX_PLY:
        return score - ply
    return score


def _from_tt_score(score: int, ply: int) -> int:
    if score >= _MATE_IN_MAX_PLY:
        return score - ply
    if score <= -_MATE_IN_MAX_PLY:
        return score + ply
    return score
