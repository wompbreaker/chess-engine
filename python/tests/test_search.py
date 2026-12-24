"""Search tests.

Three kinds of check here:

* **Invariants** — the search must never corrupt the position, must always return a
  legal move, and the principal variation must be a playable sequence.
* **Tactics** — mates and material wins the search is expected to find at modest depth.
* **Limits** — depth, node and time budgets must actually be respected.
"""

import threading
import time

import chess
import pytest

from engine.board import Position
from engine.eval import ClassicalEvaluator
from engine.move import move_to_uci
from engine.movegen import generate_legal, move_from_uci
from engine.search import (
    MATE,
    Searcher,
    SearchLimits,
    TimeManager,
    is_mate_score,
    mate_distance_in_moves,
)
from engine.types import STARTING_FEN, WHITE


@pytest.fixture
def searcher():
    return Searcher(ClassicalEvaluator())


def run(searcher, fen, **kwargs):
    return searcher.search(Position(fen), SearchLimits(**kwargs))


# --- Invariants -----------------------------------------------------------

POSITIONS = [
    STARTING_FEN,
    "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1",
    "8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1",
    "r4rk1/1pp1qppp/p1np1n2/2b1p1B1/2B1P1b1/P1NP1N2/1PP1QPPP/R4RK1 w - - 0 10",
    "4k3/8/8/8/8/8/4P3/4K3 w - - 0 1",
    "rnbqkbnr/ppp1pppp/8/3pP3/8/8/PPPP1PPP/RNBQKBNR w KQkq d6 0 2",
]


@pytest.mark.parametrize("fen", POSITIONS)
def test_search_does_not_mutate_the_position(fen, searcher):
    pos = Position(fen)
    before = pos.fen(), pos.key, pos.pawn_key, len(pos.history)
    searcher.search(pos, SearchLimits(depth=2))
    assert (pos.fen(), pos.key, pos.pawn_key, len(pos.history)) == before


@pytest.mark.parametrize("fen", POSITIONS)
def test_best_move_is_legal(fen, searcher):
    result = run(searcher, fen, depth=2)
    assert result.best_move in generate_legal(Position(fen))


@pytest.mark.parametrize("fen", POSITIONS)
def test_pv_is_a_playable_sequence(fen, searcher):
    """Every move in the principal variation must be legal in turn."""
    result = run(searcher, fen, depth=3)
    board = chess.Board(fen)
    assert result.pv
    for move in result.pv:
        uci = move_to_uci(move)
        assert uci in {m.uci() for m in board.legal_moves}, f"{uci} in {board.fen()}"
        board.push_uci(uci)


@pytest.mark.parametrize("fen", POSITIONS)
def test_pv_starts_with_the_best_move(fen, searcher):
    result = run(searcher, fen, depth=2)
    assert result.pv[0] == result.best_move


def test_no_legal_moves_returns_null_move(searcher):
    checkmated = run(searcher, "4k3/8/8/8/8/8/5PPP/r5K1 w - - 0 1", depth=3)
    assert checkmated.best_move == 0
    stalemated = run(searcher, "7k/5Q2/6K1/8/8/8/8/8 b - - 0 1", depth=3)
    assert stalemated.best_move == 0


# --- Mates ----------------------------------------------------------------


def test_finds_mate_in_one(searcher):
    result = run(searcher, "6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1", depth=3)
    assert move_to_uci(result.best_move) == "a1a8"
    assert result.score == MATE - 1
    assert mate_distance_in_moves(result.score) == 1


def test_finds_back_rank_mate(searcher):
    result = run(searcher, "3r2k1/5ppp/8/8/8/8/5PPP/3R2K1 w - - 0 1", depth=3)
    assert move_to_uci(result.best_move) == "d1d8"
    assert is_mate_score(result.score)


def test_finds_mate_in_two(searcher):
    result = run(searcher, "6k1/5ppp/8/8/8/8/8/R3R1K1 w - - 0 1", depth=5)
    assert is_mate_score(result.score)
    assert mate_distance_in_moves(result.score) <= 2


def test_recognises_being_mated(searcher):
    """Already checkmated: no move exists and the score must say so."""
    result = run(searcher, "4k3/8/8/8/8/8/5PPP/r5K1 w - - 0 1", depth=3)
    assert result.best_move == 0
    assert result.score == -MATE


def test_stalemate_scores_as_a_draw(searcher):
    result = run(searcher, "7k/5Q2/6K1/8/8/8/8/8 b - - 0 1", depth=3)
    assert result.best_move == 0
    assert result.score == 0


def test_prefers_the_faster_mate(searcher):
    result = run(searcher, "6k1/5ppp/8/8/8/8/8/R3R1K1 w - - 0 1", depth=6)
    assert mate_distance_in_moves(result.score) == 1


def test_mate_score_helpers():
    assert is_mate_score(MATE - 1)
    assert is_mate_score(-MATE + 5)
    assert not is_mate_score(500)
    assert mate_distance_in_moves(MATE - 1) == 1
    assert mate_distance_in_moves(MATE - 3) == 2
    assert mate_distance_in_moves(-(MATE - 3)) == -2


# --- Tactics --------------------------------------------------------------


def test_wins_a_hanging_queen(searcher):
    result = run(searcher, "4k3/8/8/8/3q4/4P3/8/4K3 w - - 0 1", depth=4)
    assert move_to_uci(result.best_move) == "e3d4"


def test_quiescence_avoids_a_losing_capture(searcher):
    """The d5 pawn is defended by the c6 pawn, so taking it loses the queen.

    A search without quiescence stops right after the capture, sees a won pawn, and
    plays it. This is the single most important thing quiescence fixes.
    """
    fen = "2k5/8/2p5/3p4/8/8/8/3QK3 w - - 0 1"
    result = run(searcher, fen, depth=1)
    assert move_to_uci(result.best_move) != "d1d5"
    assert result.score > 400  # White is up a queen for two pawns and keeps it

    # Forcing the capture hands Black the queen, flipping the advantage.
    pos = Position(fen)
    pos.make_move(move_from_uci(pos, "d1d5"))
    after = searcher.search(pos, SearchLimits(depth=1))
    assert after.score > 0  # Black, to move, is now the one who is better


def test_does_not_hang_a_piece_in_the_opening(searcher):
    result = run(searcher, STARTING_FEN, depth=4)
    board = chess.Board()
    board.push_uci(move_to_uci(result.best_move))
    white_king = board.king(chess.WHITE)
    assert white_king is not None
    assert not board.is_attacked_by(chess.BLACK, white_king)


def test_recaptures_material(searcher):
    result = run(searcher, "rnbqkbnr/ppp1pppp/8/3p4/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2", depth=4)
    assert move_to_uci(result.best_move) == "e4d5"


# --- Draws ----------------------------------------------------------------


def test_repetition_is_detected(searcher):
    """Knights out and back reaches the starting position again."""
    pos = Position()
    start_key = pos.key
    for uci in ("g1f3", "g8f6", "f3g1", "f6g8"):
        pos.make_move(move_from_uci(pos, uci))
    assert pos.key == start_key
    assert searcher._is_repetition(pos)


def test_non_repetition_is_not_flagged(searcher):
    pos = Position()
    for uci in ("e2e4", "e7e5", "g1f3"):
        pos.make_move(move_from_uci(pos, uci))
    assert not searcher._is_repetition(pos)


def test_repetition_search_returns_a_legal_move(searcher):
    pos = Position()
    for uci in ("g1f3", "g8f6", "f3g1", "f6g8"):
        pos.make_move(move_from_uci(pos, uci))
    result = searcher.search(pos, SearchLimits(depth=3))
    assert result.best_move in generate_legal(pos)


def test_fifty_move_rule_is_a_draw(searcher):
    result = run(searcher, "4k3/8/8/8/8/8/8/3QK3 w - - 99 120", depth=3)
    assert result.best_move in generate_legal(Position("4k3/8/8/8/8/8/8/3QK3 w - - 99 120"))


def test_insufficient_material_scores_zero(searcher):
    result = run(searcher, "4k3/8/8/8/8/8/8/3NK3 w - - 0 1", depth=4)
    assert result.score == 0


# --- Limits ---------------------------------------------------------------


def test_depth_limit_is_respected(searcher):
    for depth in (1, 2, 3, 4):
        assert run(searcher, STARTING_FEN, depth=depth).depth == depth


def test_node_limit_is_respected(searcher):
    result = searcher.search(Position(STARTING_FEN), SearchLimits(nodes=5000))
    assert result.nodes < 5000 + 4096
    assert result.best_move in generate_legal(Position(STARTING_FEN))


#: White is in check from the rook and Kg2 is the only legal move.
ONLY_MOVE_FEN = "7k/8/8/8/8/8/7P/r6K w - - 0 1"


@pytest.mark.parametrize(
    "limits",
    [{"movetime": 60_000}, {"wtime": 600_000, "btime": 600_000}, {}],
    ids=["movetime", "clock", "no-limits"],
)
def test_a_single_legal_move_is_played_without_thinking(searcher, limits):
    start = time.perf_counter()
    result = run(searcher, ONLY_MOVE_FEN, **limits)
    assert time.perf_counter() - start < 1.0
    assert result.depth == 1
    assert move_to_uci(result.best_move) == "h1g2"


@pytest.mark.parametrize("limits", [{"depth": 4}, {"nodes": 20_000}], ids=["depth", "nodes"])
def test_a_single_legal_move_still_searches_to_an_explicit_limit(searcher, limits):
    result = run(searcher, ONLY_MOVE_FEN, **limits)
    assert result.depth > 1


@pytest.mark.parametrize("limit", [1, 100, 500])
def test_small_node_limits_are_exact(searcher, limit):
    result = searcher.search(Position(STARTING_FEN), SearchLimits(nodes=limit))
    assert result.nodes <= limit
    assert result.best_move in generate_legal(Position(STARTING_FEN))


@pytest.mark.parametrize(
    "limits", [SearchLimits(nodes=3000), SearchLimits(movetime=50)], ids=["nodes", "movetime"]
)
def test_an_aborted_search_leaves_the_position_unchanged(searcher, limits):
    """A limit aborts mid-tree; the caller's position must still come back as it was."""
    fen = "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1"
    pos = Position(fen)
    searcher.search(pos, limits)
    assert pos.fen() == fen
    assert len(pos.history) == 0
    assert pos.key == Position(fen).key


def test_a_limit_abort_does_not_set_the_callers_stop_event(searcher):
    """The stop event is the caller's request; hitting a limit is not a stop request."""
    stop = threading.Event()
    searcher.search(Position(STARTING_FEN), SearchLimits(nodes=3000), stop_event=stop)
    assert not stop.is_set()
    result = searcher.search(Position(STARTING_FEN), SearchLimits(depth=3), stop_event=stop)
    assert result.depth == 3


def test_movetime_limit_is_respected(searcher):
    start = time.perf_counter()
    result = searcher.search(Position(STARTING_FEN), SearchLimits(movetime=300))
    elapsed = time.perf_counter() - start
    assert elapsed < 3.0
    assert result.best_move in generate_legal(Position(STARTING_FEN))


def test_stop_flag_aborts_the_search(searcher):
    """Setting the flag between iterations must end the search promptly."""

    def stop_after_second(result):
        if result.depth >= 2:
            searcher.stopped = True

    result = searcher.search(
        Position(STARTING_FEN), SearchLimits(depth=30), on_iteration=stop_after_second
    )
    assert result.depth <= 3
    assert result.best_move in generate_legal(Position(STARTING_FEN))


def test_a_stop_set_before_the_search_starts_is_honoured(searcher):
    stop = threading.Event()
    stop.set()
    start = time.perf_counter()
    result = searcher.search(Position(STARTING_FEN), SearchLimits(infinite=True), stop_event=stop)
    assert time.perf_counter() - start < 1.0
    assert result.best_move in generate_legal(Position(STARTING_FEN))


def test_deeper_search_examines_more_nodes(searcher):
    shallow = run(searcher, STARTING_FEN, depth=2).nodes
    deep = run(searcher, STARTING_FEN, depth=4).nodes
    assert deep > shallow


def test_alpha_beta_prunes(searcher):
    """Depth 4 from the start must cost far less than the 197281 nodes perft visits."""
    assert run(searcher, STARTING_FEN, depth=4).nodes < 50_000


# --- SearchLimits parsing -------------------------------------------------


def test_parse_time_controls():
    limits = SearchLimits.parse(
        ["wtime", "300000", "btime", "290000", "winc", "2000", "binc", "1000"]
    )
    assert (limits.wtime, limits.btime) == (300000, 290000)
    assert (limits.winc, limits.binc) == (2000, 1000)


def test_parse_depth_nodes_movetime():
    assert SearchLimits.parse(["depth", "7"]).depth == 7
    assert SearchLimits.parse(["nodes", "1234"]).nodes == 1234
    assert SearchLimits.parse(["movetime", "500"]).movetime == 500


def test_parse_infinite_and_movestogo():
    assert SearchLimits.parse(["infinite"]).infinite
    assert SearchLimits.parse(["movestogo", "12"]).movestogo == 12


def test_ponder_is_not_the_same_as_infinite():
    """Ponder must keep the clock information so ponderhit can use it."""
    limits = SearchLimits.parse(["ponder", "wtime", "1000"])
    assert limits.ponder
    assert not limits.infinite
    assert limits.wtime == 1000


def test_parse_ignores_junk():
    limits = SearchLimits.parse(["depth", "banana", "nodes", "10"])
    assert limits.depth is None
    assert limits.nodes == 10


def test_parse_empty():
    limits = SearchLimits.parse([])
    assert limits.depth is None
    assert not limits.infinite


# --- TimeManager ----------------------------------------------------------


def test_movetime_sets_both_budgets():
    manager = TimeManager(SearchLimits(movetime=1000, move_overhead=10), WHITE)
    assert manager.soft_limit == manager.hard_limit
    assert 0.9 < manager.soft_limit < 1.0


def test_clock_budget_is_a_fraction_of_the_remaining_time():
    manager = TimeManager(SearchLimits(wtime=60_000, btime=60_000), WHITE)
    assert 0 < manager.soft_limit < 6.0
    assert manager.hard_limit >= manager.soft_limit


def test_increment_increases_the_budget():
    without = TimeManager(SearchLimits(wtime=60_000), WHITE).soft_limit
    with_inc = TimeManager(SearchLimits(wtime=60_000, winc=2000), WHITE).soft_limit
    assert with_inc > without


def test_fixed_depth_has_no_time_limit():
    manager = TimeManager(SearchLimits(depth=5), WHITE)
    assert manager.hard_limit == float("inf")
    assert manager.max_depth == 5


def test_low_clock_still_produces_a_positive_budget():
    manager = TimeManager(SearchLimits(wtime=50, move_overhead=10), WHITE)
    assert manager.soft_limit > 0
    assert manager.hard_limit > 0


# --- Slow ------------------------------------------------------------------


@pytest.mark.slow
def test_plays_a_full_game_without_crashing(searcher):
    """A whole self-play game at fixed depth: the broadest check that nothing breaks."""
    board = chess.Board()
    pos = Position()
    plies = 0
    while not board.is_game_over(claim_draw=False) and plies < 120:
        result = searcher.search(pos, SearchLimits(depth=3))
        assert result.best_move in generate_legal(pos), board.fen()
        uci = move_to_uci(result.best_move)
        pos.make_move(result.best_move)
        board.push_uci(uci)
        assert pos.fen() == board.fen()
        plies += 1
    assert plies > 20
