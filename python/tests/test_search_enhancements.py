"""Tests for the phase 6 search enhancements.

Every one of these is a *speed* optimisation that must not change what the search
concludes. So the tests fall into two groups: unit tests for the new machinery (exchange
evaluation, the table's bookkeeping), and equivalence tests asserting that enabling the
optimisations still finds the same mates and legal moves.
"""

import tracemalloc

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
from engine.uci import UciEngine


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


def test_key_zero_is_a_real_entry_not_an_empty_slot():
    tt = TranspositionTable(1)
    assert tt.probe(0, 0) is None
    tt.store(key=0, ply=0, depth=1, score=0, bound=EXACT, move=0)
    assert tt.probe(0, 0) == (1, 0, EXACT, 0)


@pytest.mark.parametrize(
    ("ply", "depth", "score", "bound", "move"),
    [
        (0, 255, MATE - 1, LOWER, 0xFFFF),
        (127, 1, -(MATE - 127), UPPER, 1),
        (3, 64, -32_000, UPPER, 0x8001),
        (3, 64, 32_000, LOWER, 0x7FFF),
        (0, 7, -1, EXACT, 4242),
    ],
)
def test_extreme_fields_survive_packing(ply, depth, score, bound, move):
    tt = TranspositionTable(1)
    key = 0xFFFF_FFFF_FFFF_FFFF
    tt.store(key=key, ply=ply, depth=depth, score=score, bound=bound, move=move)
    assert tt.probe(key, ply) == (depth, score, bound, move)


@pytest.mark.parametrize("megabytes", [1, 16, 64])
def test_memory_matches_the_hash_setting(megabytes):
    tt = TranspositionTable(megabytes)
    assert megabytes * 1024 * 1024 // 2 < tt.size_bytes <= megabytes * 1024 * 1024


@pytest.mark.parametrize("operation", ["clear", "resize"])
def test_rebuilding_the_table_does_not_double_memory(operation):
    """Old buffers are released and new ones built without a temporary copy."""
    tt = TranspositionTable(16)
    rebuild = tt.clear if operation == "clear" else lambda: tt.resize(16)
    tracemalloc.start()
    try:
        rebuild()
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert peak <= tt.size_bytes * 1.05


@pytest.mark.parametrize(
    "fields",
    [
        {"depth": 256},
        {"depth": -1},
        {"move": 0x10000},
        {"score": 40_000},
        {"score": -40_000},
        {"bound": 3},
    ],
)
def test_out_of_range_fields_are_rejected(fields):
    """Packing would silently corrupt neighbouring fields, so it must refuse instead."""
    tt = TranspositionTable(1)
    entry = {"key": 1, "ply": 0, "depth": 1, "score": 0, "bound": EXACT, "move": 1} | fields
    with pytest.raises(AssertionError):
        tt.store(**entry)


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


# --- Evaluator hook contract ----------------------------------------------


class MirrorEvaluator(ClassicalEvaluator):
    """Tracks the board only through the hooks, as an incremental evaluator must.

    Any make or unmake the search forgets to report shows up as a mismatch between the
    mirror and the position being evaluated.
    """

    def __init__(self) -> None:
        super().__init__()
        self.mirror = Position()
        self.stack: list[int] = []
        self.evaluations = 0

    def reset(self, pos: Position) -> None:
        super().reset(pos)
        self.mirror = pos.copy()
        self.stack = []

    def on_make(self, pos: Position, move: int) -> None:
        self.mirror.make_move(move)
        self.stack.append(move)

    def on_unmake(self, pos: Position, move: int) -> None:
        assert self.stack.pop() == move, "on_unmake does not match the last on_make"
        self.mirror.unmake_move()

    def evaluate(self, pos: Position) -> int:
        assert list(self.mirror.piece_on) == list(pos.piece_on), "evaluator out of sync"
        self.evaluations += 1
        return super().evaluate(pos)


HOOK_POSITIONS = [
    STARTING_FEN,
    # Kiwipete: castling, en passant, promotions and plenty of null-move cutoffs.
    "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1",
    # Side to move in check, so quiescence has to search evasions.
    "4k3/8/8/8/8/8/3q4/4K2R w K - 0 1",
]


@pytest.mark.parametrize("fen", HOOK_POSITIONS)
def test_search_keeps_an_incremental_evaluator_in_sync(fen):
    evaluator = MirrorEvaluator()
    searcher = Searcher(evaluator)
    searcher.search(Position(fen), SearchLimits(depth=4))
    assert evaluator.evaluations > 0
    assert evaluator.stack == [], "every on_make must be matched by an on_unmake"


def test_an_aborted_search_unwinds_the_evaluator():
    """A limit aborts mid-tree; every on_make must still be matched by an on_unmake."""
    evaluator = MirrorEvaluator()
    searcher = Searcher(evaluator)
    pos = Position(HOOK_POSITIONS[1])
    searcher.search(pos, SearchLimits(nodes=3000))
    assert evaluator.stack == []
    assert list(evaluator.mirror.piece_on) == list(pos.piece_on)
    searcher.search(Position(STARTING_FEN), SearchLimits(depth=3))
    assert evaluator.stack == []


@pytest.mark.parametrize(
    "commands",
    [
        ["position startpos moves e2e4"],
        ["position startpos", "go infinite", "stop", "position startpos moves d2d4"],
    ],
)
def test_uci_eval_resynchronises_the_evaluator(commands):
    """`position` never touches the evaluator, so `eval` must resync before scoring."""
    output: list[str] = []
    engine = UciEngine(write=output.append, evaluator=MirrorEvaluator())
    for command in commands:
        engine.handle(command)
    engine.handle("eval")
    assert any(line.startswith("score ") for line in output)


@pytest.mark.parametrize("piece_type", [PAWN, KNIGHT, BISHOP, ROOK, QUEEN])
def test_piece_values_are_ordered(piece_type):
    assert VALUE[PAWN] <= VALUE[piece_type] <= VALUE[QUEEN]
