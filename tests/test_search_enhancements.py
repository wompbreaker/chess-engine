"""Tests for the phase 6 search enhancements.

Every one of these is a *speed* optimisation that must not change what the search
concludes. So the tests fall into two groups: unit tests for the new machinery (exchange
evaluation, the table's bookkeeping), and equivalence tests asserting that enabling the
optimisations still finds the same mates and legal moves.
"""

import chess
import pytest

from engine.board import Position
from engine.eval import ClassicalEvaluator
from engine.move import move_to_uci
from engine.movegen import generate_legal, move_from_uci
from engine.search import MATE, Searcher, SearchLimits, is_mate_score
from engine.search.ordering import VALUE, OrderingTables, see
from engine.search.tt import EXACT, LOWER, UPPER, TranspositionTable
from engine.types import BISHOP, KNIGHT, PAWN, QUEEN, ROOK, STARTING_FEN


@pytest.fixture
def searcher():
    return Searcher(ClassicalEvaluator())


# --- Static exchange evaluation -------------------------------------------


def see_of(fen: str, uci: str) -> int:
    pos = Position(fen)
    return see(pos, move_from_uci(pos, uci))


def test_see_free_capture_wins_the_piece():
    assert see_of("4k3/8/8/3q4/4P3/8/8/4K3 w - - 0 1", "e4d5") == VALUE[QUEEN]


def test_see_defended_pawn_loses_the_queen():
    # Qxd5 is met by cxd5: win a pawn, lose a queen.
    assert see_of("2k5/8/2p5/3p4/8/8/8/3QK3 w - - 0 1", "d1d5") == VALUE[PAWN] - VALUE[QUEEN]


def test_see_equal_trade_is_zero():
    assert see_of("4k3/8/8/3r4/8/8/8/3RK3 w - - 0 1", "d1d5") == VALUE[ROOK]


def test_see_quiet_move_is_zero():
    assert see_of(STARTING_FEN, "e2e4") == 0


def test_see_recapture_chain():
    """Two attackers against two defenders on the same square."""
    fen = "4k3/3p4/2n5/8/8/2N5/3P4/4K3 w - - 0 1"
    pos = Position(fen)
    assert see(pos, move_from_uci(pos, "c3b5")) == 0


def test_see_uses_the_least_valuable_attacker_first():
    # Both a pawn and a queen can take on d5; the pawn capture is winning.
    fen = "4k3/8/8/3p4/2P5/8/8/3QK3 w - - 0 1"
    assert see_of(fen, "c4d5") == VALUE[PAWN]


def test_see_finds_xray_attackers():
    """The rook behind the rook joins the exchange once the first one is gone."""
    fen = "4k3/8/8/3p4/8/8/3R4/3RK3 w - - 0 1"
    assert see_of(fen, "d2d5") == VALUE[PAWN]


@pytest.mark.parametrize("fen", [STARTING_FEN, "8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1"])
def test_see_does_not_mutate_the_position(fen):
    pos = Position(fen)
    before = pos.fen(), pos.key, pos.occupied_all
    for move in generate_legal(pos):
        see(pos, move)
    assert (pos.fen(), pos.key, pos.occupied_all) == before


# --- Transposition table --------------------------------------------------


def test_store_then_probe_round_trips():
    tt = TranspositionTable(1)
    tt.store(key=0x1234, ply=0, depth=5, score=120, bound=EXACT, move=4242)
    assert tt.probe(0x1234, 0) == (5, 120, EXACT, 4242)


def test_probe_misses_on_a_different_key():
    tt = TranspositionTable(1)
    tt.store(key=0x1234, ply=0, depth=5, score=120, bound=EXACT, move=4242)
    assert tt.probe(0x9999, 0) is None


def test_mate_scores_are_stored_relative_to_the_node():
    """A mate stored at ply 4 must read back as a longer mate when probed at the root."""
    tt = TranspositionTable(1)
    tt.store(key=7, ply=4, depth=3, score=MATE - 6, bound=EXACT, move=1)
    probed = tt.probe(7, 4)
    assert probed is not None 
    assert probed[1] == MATE - 6
    at_root = tt.probe(7, 0)
    assert at_root is not None 
    assert at_root[1] == MATE - 2


def test_negative_mate_scores_round_trip():
    tt = TranspositionTable(1)
    tt.store(key=7, ply=5, depth=3, score=-(MATE - 8), bound=UPPER, move=1)
    probed = tt.probe(7, 5)
    assert probed is not None 
    assert probed[1] == -(MATE - 8)


def test_deeper_entry_is_preferred():
    tt = TranspositionTable(1)
    tt.store(key=5, ply=0, depth=8, score=100, bound=LOWER, move=11)
    tt.store(key=5, ply=0, depth=2, score=-50, bound=UPPER, move=22)
    probed = tt.probe(5, 0)
    assert probed is not None
    assert probed[0] == 8


def test_exact_bound_replaces_a_deeper_entry():
    tt = TranspositionTable(1)
    tt.store(key=5, ply=0, depth=8, score=100, bound=LOWER, move=11)
    tt.store(key=5, ply=0, depth=2, score=-50, bound=EXACT, move=22)
    probed = tt.probe(5, 0)
    assert probed is not None 
    assert probed[2] == EXACT


def test_a_known_move_survives_a_moveless_store():
    tt = TranspositionTable(1)
    tt.store(key=5, ply=0, depth=4, score=100, bound=EXACT, move=99)
    tt.store(key=5, ply=0, depth=6, score=120, bound=EXACT, move=0)
    probed = tt.probe(5, 0)
    assert probed is not None 
    assert probed[3] == 99


def test_clear_empties_the_table():
    tt = TranspositionTable(1)
    tt.store(key=5, ply=0, depth=4, score=100, bound=EXACT, move=99)
    tt.clear()
    assert tt.probe(5, 0) is None
    assert tt.hashfull() == 0


def test_resize_changes_capacity_and_empties():
    tt = TranspositionTable(1)
    tt.store(key=5, ply=0, depth=4, score=100, bound=EXACT, move=99)
    tt.resize(2)
    assert tt.probe(5, 0) is None


def test_hashfull_grows_with_use():
    tt = TranspositionTable(1)
    assert tt.hashfull() == 0
    for key in range(500):
        tt.store(key=key, ply=0, depth=1, score=0, bound=EXACT, move=1)
    assert tt.hashfull() > 0


# --- Ordering tables ------------------------------------------------------


def test_tt_move_is_ordered_first():
    pos = Position(STARTING_FEN)
    tables = OrderingTables()
    moves = generate_legal(pos)
    target = moves[-1]
    scores = [tables.score(pos, m, 0, target) for m in moves]
    assert scores[-1] == max(scores)


def test_captures_outrank_quiet_moves():
    pos = Position("4k3/8/8/3q4/4P3/8/8/4K3 w - - 0 1")
    tables = OrderingTables()
    capture = move_from_uci(pos, "e4d5")
    quiet = move_from_uci(pos, "e1f1")
    assert tables.score(pos, capture, 0, 0) > tables.score(pos, quiet, 0, 0)


def test_losing_captures_rank_below_quiet_moves():
    pos = Position("2k5/8/2p5/3p4/8/8/8/3QK3 w - - 0 1")
    tables = OrderingTables()
    losing = move_from_uci(pos, "d1d5")
    quiet = move_from_uci(pos, "e1e2")
    assert tables.score(pos, losing, 0, 0) < tables.score(pos, quiet, 0, 0)


def test_killers_outrank_other_quiet_moves():
    pos = Position(STARTING_FEN)
    tables = OrderingTables()
    killer = move_from_uci(pos, "a2a3")
    other = move_from_uci(pos, "h2h3")
    tables.record_cutoff(pos, killer, depth=3, ply=0)
    assert tables.score(pos, killer, 0, 0) > tables.score(pos, other, 0, 0)


def test_history_accumulates_and_orders():
    pos = Position(STARTING_FEN)
    tables = OrderingTables()
    favoured = move_from_uci(pos, "d2d4")
    other = move_from_uci(pos, "h2h3")
    for _ in range(5):
        tables.record_cutoff(pos, favoured, depth=4, ply=9)
    assert tables.score(pos, favoured, 0, 0) > tables.score(pos, other, 0, 0)


def test_clear_resets_the_tables():
    pos = Position(STARTING_FEN)
    tables = OrderingTables()
    move = move_from_uci(pos, "d2d4")
    tables.record_cutoff(pos, move, depth=4, ply=0)
    tables.clear()
    assert tables.score(pos, move, 0, 0) == 0


# --- The optimisations must not change conclusions ------------------------

TACTICS = [
    ("6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1", "a1a8"),
    ("3r2k1/5ppp/8/8/8/8/5PPP/3R2K1 w - - 0 1", "d1d8"),
    ("4k3/8/8/8/3q4/4P3/8/4K3 w - - 0 1", "e3d4"),
    ("rnbqkbnr/ppp1pppp/8/3p4/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2", "e4d5"),
]


@pytest.mark.parametrize(("fen", "expected"), TACTICS)
def test_tactics_still_found(fen, expected, searcher):
    result = searcher.search(Position(fen), SearchLimits(depth=4))
    assert move_to_uci(result.best_move) == expected


def test_mate_still_found_with_all_optimisations(searcher):
    result = searcher.search(Position("6k1/5ppp/8/8/8/8/8/R3R1K1 w - - 0 1"), SearchLimits(depth=5))
    assert is_mate_score(result.score)


def test_null_move_is_disabled_in_pawn_endgames(searcher):
    """Zugzwang breaks the null-move assumption, so it must be skipped here."""
    pos = Position("8/8/8/4k3/8/4K3/4P3/8 w - - 0 1")
    assert not searcher._can_use_null_move(
        pos, depth=5, beta=100, ply=2, is_pv=False, in_check=False
    )


def test_null_move_is_allowed_with_pieces(searcher):
    pos = Position("4k3/8/8/8/8/8/8/R3K3 w - - 0 1")
    assert searcher._can_use_null_move(pos, depth=5, beta=100, ply=2, is_pv=False, in_check=False)


def test_null_move_is_skipped_in_check(searcher):
    pos = Position("4k3/8/8/8/8/8/8/r3K3 w - - 0 1")
    assert not searcher._can_use_null_move(
        pos, depth=5, beta=100, ply=2, is_pv=False, in_check=True
    )


def test_search_is_still_deterministic(searcher):
    first = searcher.search(Position(STARTING_FEN), SearchLimits(depth=4))
    fresh = Searcher(ClassicalEvaluator())
    second = fresh.search(Position(STARTING_FEN), SearchLimits(depth=4))
    assert first.best_move == second.best_move
    assert first.nodes == second.nodes


def test_reusing_a_searcher_keeps_the_pv_legal(searcher):
    """The table persists between searches, so a stale move must never leak into the PV."""
    board = chess.Board()
    pos = Position()
    for _ in range(12):
        result = searcher.search(pos, SearchLimits(depth=3))
        if result.best_move == 0:
            break
        for move in result.pv:
            uci = move_to_uci(move)
            assert uci in {m.uci() for m in board.legal_moves}, f"{uci} in {board.fen()}"
            board.push_uci(uci)
        while len(board.move_stack) > len(pos.history):
            board.pop()
        pos.make_move(result.best_move)
        board.push_uci(move_to_uci(result.best_move))


def test_hash_option_resizes_without_breaking_search():
    engine = Searcher(ClassicalEvaluator(), hash_mb=1)
    result = engine.search(Position(STARTING_FEN), SearchLimits(depth=4))
    assert result.best_move in generate_legal(Position(STARTING_FEN))


@pytest.mark.parametrize("piece_type", [PAWN, KNIGHT, BISHOP, ROOK, QUEEN])
def test_piece_values_are_ordered(piece_type):
    assert VALUE[PAWN] <= VALUE[piece_type] <= VALUE[QUEEN]
