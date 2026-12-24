"""Perft: the correctness gate for move generation.

Cases are split by node count rather than by position. CI runs everything cheap enough
to stay fast; ``pytest -m slow`` runs the full suite.
"""

from pathlib import Path

import chess
import pytest

from engine.board import Position
from engine.move import move_to_uci
from engine.movegen import generate_legal
from engine.perft import divide, perft

DATA = Path(__file__).resolve().parents[2] / "data"

#: Entries above this many nodes are deferred to the slow tier, to keep CI quick.
FAST_NODE_BUDGET = 50_000


def load_epd(name: str) -> list[tuple[str, int, int]]:
    """Parse ``<fen> ;D<depth> <nodes> ...`` into (fen, depth, nodes) triples."""
    cases = []
    for line in (DATA / name).read_text().splitlines():
        parsed_line = line.split("#")[0].strip()
        if not parsed_line:
            continue
        fen, *depth_fields = parsed_line.split(";")
        for field in depth_fields:
            depth_text, nodes_text = field.split()
            cases.append((fen.strip(), int(depth_text[1:]), int(nodes_text)))
    return cases


STANDARD = load_epd("perft_standard.epd")
EDGE_CASES = load_epd("perft_edge_cases.epd")
ALL_CASES = STANDARD + EDGE_CASES


def split_by_cost(cases):
    fast = [c for c in cases if c[2] <= FAST_NODE_BUDGET]
    slow = [c for c in cases if c[2] > FAST_NODE_BUDGET]
    return fast, slow


FAST_CASES, SLOW_CASES = split_by_cost(ALL_CASES)


def case_id(case):
    fen, depth, _ = case
    return f"{fen.split()[0][:24]}-d{depth}"


def test_suites_are_well_formed():
    assert len(STANDARD) >= 25
    assert len(EDGE_CASES) >= 30
    for fen, depth, nodes in ALL_CASES:
        assert depth >= 1
        assert nodes >= 1
        assert Position(fen).fen()  # parses


@pytest.mark.parametrize("case", FAST_CASES, ids=case_id)
def test_perft_fast(case):
    fen, depth, expected = case
    assert perft(Position(fen), depth) == expected


@pytest.mark.slow
@pytest.mark.parametrize("case", SLOW_CASES, ids=case_id)
def test_perft_slow(case):
    fen, depth, expected = case
    assert perft(Position(fen), depth) == expected


def test_divide_sums_to_perft():
    for fen, depth, expected in FAST_CASES:
        if depth < 2:
            continue
        counts = divide(Position(fen), depth)
        assert sum(counts.values()) == expected, fen


def test_divide_matches_python_chess():
    """Per-root-move counts, which is what localises a movegen bug to one move."""
    for fen, depth, _ in FAST_CASES:
        if depth < 2 or depth > 3:
            continue
        ours = divide(Position(fen), depth)
        board = chess.Board(fen)
        theirs = {}
        for move in board.legal_moves:
            board.push(move)
            theirs[move.uci()] = reference_perft(board, depth - 1)
            board.pop()
        assert ours == theirs, fen


def reference_perft(board: chess.Board, depth: int) -> int:
    if depth == 0:
        return 1
    if depth == 1:
        return board.legal_moves.count()
    total = 0
    for move in board.legal_moves:
        board.push(move)
        total += reference_perft(board, depth - 1)
        board.pop()
    return total


def test_perft_leaves_position_unchanged():
    for fen, depth, _ in FAST_CASES:
        pos = Position(fen)
        before = pos.fen(), pos.key, pos.pawn_key
        perft(pos, depth)
        assert (pos.fen(), pos.key, pos.pawn_key) == before
        assert pos.history == []


def test_perft_depth_zero_is_one():
    assert perft(Position(), 0) == 1
    assert divide(Position(), 0) == {}


def test_divide_keys_are_legal_uci():
    pos = Position(STANDARD[0][0])
    counts = divide(pos, 1)
    board = chess.Board(STANDARD[0][0])
    assert set(counts) == {m.uci() for m in board.legal_moves}
    assert all(v == 1 for v in counts.values())
    assert set(counts) == {move_to_uci(m) for m in generate_legal(pos)}
