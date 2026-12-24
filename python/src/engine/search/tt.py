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

from array import array

from ..types import Move

#: The stored score is the true value of the position.
EXACT = 0
#: A beta cutoff: the true value is at least the stored score.
LOWER = 1
#: No move beat alpha: the true value is at most the stored score.
UPPER = 2

#: Two 64-bit words per entry: the full key, and the packed data word below.
_BYTES_PER_ENTRY = 16

# Data word layout. The valid bit keeps an empty slot (0) distinct from a stored entry,
# so a position whose key happens to be 0 still works.
_MOVE_MASK = 0xFFFF
_SCORE_SHIFT = 16
_SCORE_OFFSET = 1 << 15  # scores are signed; stored as score + offset in 16 bits
_BOUND_SHIFT = 32
_DEPTH_SHIFT = 34
_GENERATION_SHIFT = 42
_VALID = 1 << 63


class TranspositionTable:
    """Direct-mapped table with depth-preferred replacement.

    Entries live in two preallocated ``array('Q')`` buffers rather than Python objects,
    so memory use matches the ``Hash`` setting and the layout maps directly onto a
    16-byte C++ struct.
    """

    __slots__ = ("_data", "_generation", "_keys", "_mask", "entries_used")

    def __init__(self, megabytes: int = 16) -> None:
        self._keys = array("Q")
        self._data = array("Q")
        self._mask = 0
        self._generation = 0
        self.entries_used = 0
        self.resize(megabytes)

    def resize(self, megabytes: int) -> None:
        count = max(1024, (megabytes * 1024 * 1024) // _BYTES_PER_ENTRY)
        size = 1 << (count.bit_length() - 1)  # round down to a power of two
        self._mask = size - 1
        self.clear()

    def clear(self) -> None:
        size = self._mask + 1
        # Release the old buffers before allocating, and build by repetition rather
        # than from a zeroed bytes object, so peak memory stays at the Hash setting.
        self._keys = array("Q")
        self._data = array("Q")
        self._keys = array("Q", [0]) * size
        self._data = array("Q", [0]) * size
        self._generation = 0
        self.entries_used = 0

    @property
    def size_bytes(self) -> int:
        """Bytes held by the entry buffers."""
        return (len(self._keys) + len(self._data)) * 8

    def new_search(self) -> None:
        """Age the table so this search's entries outrank the previous one's."""
        self._generation = (self._generation + 1) & 0xFF

    def probe(self, key: int, ply: int) -> tuple[int, int, int, Move] | None:
        """Return ``(depth, score, bound, move)`` or ``None``."""
        index = key & self._mask
        data = self._data[index]
        if not data or self._keys[index] != key:
            return None
        score = ((data >> _SCORE_SHIFT) & 0xFFFF) - _SCORE_OFFSET
        return (
            (data >> _DEPTH_SHIFT) & 0xFF,
            _from_tt_score(score, ply),
            (data >> _BOUND_SHIFT) & 0x3,
            data & _MOVE_MASK,
        )

    def store(self, key: int, ply: int, depth: int, score: int, bound: int, move: Move) -> None:
        """Store an entry. Each field must fit its slot in the packed data word."""
        stored_score = _to_tt_score(score, ply)
        # Out-of-range values would silently spill into neighbouring fields. These
        # bounds are also the field widths the C++ entry struct needs.
        assert 0 <= depth <= 0xFF, depth
        assert -_SCORE_OFFSET <= stored_score < _SCORE_OFFSET, score
        assert 0 <= bound <= UPPER, bound
        assert 0 <= move <= _MOVE_MASK, move
        index = key & self._mask
        existing = self._data[index]

        if not existing:
            self.entries_used += 1
        elif self._keys[index] == key:
            # A move is worth keeping even when the new search found none.
            if move == 0:
                move = existing & _MOVE_MASK
            if depth < (existing >> _DEPTH_SHIFT) & 0xFF and bound != EXACT:
                return
        elif (existing >> _GENERATION_SHIFT) & 0xFF == self._generation and (
            existing >> _DEPTH_SHIFT
        ) & 0xFF > depth:
            return  # a deeper entry from this same search is worth more than this one

        self._keys[index] = key
        self._data[index] = (
            _VALID
            | self._generation << _GENERATION_SHIFT
            | depth << _DEPTH_SHIFT
            | bound << _BOUND_SHIFT
            | (stored_score + _SCORE_OFFSET) << _SCORE_SHIFT
            | move
        )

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
