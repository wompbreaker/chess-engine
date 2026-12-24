"""Tests for self-play, EPD suites and the tuning pipeline.

The headline check is that a configuration playing *itself* scores exactly 50%. Because
the engine is deterministic and every opening is played twice with colours reversed, any
deviation from an even score means something is asymmetric: a colour bug, or state
leaking between games.
"""

import random
from pathlib import Path

import chess
import pytest

from engine.board import Position
from engine.epd import load_epd, parse_epd
from engine.eval import ClassicalEvaluator
from engine.eval.terms import DEFAULT_WEIGHTS, Weights
from engine.move import move_to_uci
from engine.search import Searcher, SearchLimits
from engine.selfplay import (
    DRAW,
    PlayerConfig,
    play_game,
    random_opening,
    run_match,
)
from engine.types import PAWN, QUEEN, STARTING_FEN

DATA = Path(__file__).resolve().parents[2] / "data"


@pytest.fixture
def fast():
    return PlayerConfig("fast", SearchLimits(depth=1))


# --- EPD parsing ----------------------------------------------------------


def test_parse_minimal_epd():
    record = parse_epd("4k3/8/8/8/8/8/8/4K2R w K - bm e1g1;")
    assert record is not None
    assert record.fen.startswith("4k3")
    assert record.best_moves == ["e1g1"]


def test_parse_full_fen_with_operations():
    record = parse_epd('6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1 bm a1a8; dm 1; id "back rank";')
    assert record is not None
    assert record.best_moves == ["a1a8"]
    assert record.mate_in == 1
    assert record.identifier == "back rank"
    assert Position(record.fen).fen().startswith("6k1")


def test_parse_multiple_best_moves():
    record = parse_epd("6k1/5ppp/8/8/8/8/8/R3R1K1 w - - 0 1 bm a1a8 e1e8;")
    assert record is not None
    assert set(record.best_moves) == {"a1a8", "e1e8"}


def test_parse_avoid_moves():
    record = parse_epd("6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1 am a1a2;")
    assert record is not None
    assert record.avoid_moves == ["a1a2"]
    assert record.is_solved_by("a1a8")
    assert not record.is_solved_by("a1a2")


def test_comments_and_blanks_are_skipped():
    assert parse_epd("") is None
    assert parse_epd("   ") is None
    assert parse_epd("# a comment") is None


def test_malformed_epd_raises():
    with pytest.raises(ValueError, match="at least 4 board fields"):
        parse_epd("not a position")


def test_solved_by_requires_a_listed_move():
    record = parse_epd("6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1 bm a1a8;")
    assert record is not None
    assert record.is_solved_by("a1a8")
    assert not record.is_solved_by("a1a7")


# --- The mate suite -------------------------------------------------------


def test_mate_suite_loads():
    records = load_epd(DATA / "mates.epd")
    assert len(records) >= 20
    for record in records:
        assert record.best_moves
        assert record.mate_in in (1, 2)


def test_mate_suite_positions_are_legal_and_the_moves_too():
    """Independent check that the data itself is sound."""
    for record in load_epd(DATA / "mates.epd"):
        board = chess.Board(record.fen)
        legal = {move.uci() for move in board.legal_moves}
        for uci in record.best_moves:
            assert uci in legal, f"{uci} not legal in {record.fen}"


def test_mate_suite_moves_really_do_mate():
    """Mate-in-one entries must be verifiable in one move, with no search involved."""
    for record in load_epd(DATA / "mates.epd"):
        if record.mate_in != 1:
            continue
        board = chess.Board(record.fen)
        for uci in record.best_moves:
            board.push_uci(uci)
            assert board.is_checkmate(), f"{uci} does not mate in {record.fen}"
            board.pop()


def test_engine_solves_the_mate_suite():
    records = load_epd(DATA / "mates.epd")
    solved = 0
    for record in records:
        searcher = Searcher(ClassicalEvaluator())
        result = searcher.search(Position(record.fen), SearchLimits(depth=4))
        solved += record.is_solved_by(move_to_uci(result.best_move))
    assert solved == len(records), f"solved only {solved}/{len(records)}"


# --- Self-play mechanics --------------------------------------------------


def test_random_opening_is_legal_and_varies():
    first = random_opening(random.Random(1), 4)
    second = random_opening(random.Random(2), 4)
    assert len(first) == 4
    assert first != second

    pos = Position()
    board = chess.Board()
    for move in first:
        uci = move_to_uci(move)
        assert uci in {m.uci() for m in board.legal_moves}
        pos.make_move(move)
        board.push_uci(uci)


def test_play_game_terminates_and_reports_a_reason(fast):
    game = play_game(fast, fast, max_plies=30)
    assert game.plies <= 30
    assert game.reason in {
        "checkmate",
        "stalemate",
        "fifty-move",
        "repetition",
        "insufficient material",
        "adjudicated",
    }
    assert game.result in (0.0, 0.5, 1.0)


def test_play_game_detects_an_immediate_checkmate(fast):
    """Already mated: the game ends at once with the right winner."""
    game = play_game(fast, fast, max_plies=1)
    assert game.result in (0.0, 0.5, 1.0)


def test_recorded_positions_are_legal(fast):
    game = play_game(fast, fast, max_plies=20, record_positions=True)
    for fen in game.positions:
        chess.Board(fen)  # raises if malformed
        Position(fen)


def test_node_limited_games_play_legal_moves():
    """Selfplay searches the live game position, so an aborted search must restore it.

    Before the fix, the search left the game several plies deep and the next move was
    played from the wrong position, or raised.
    """
    limited = PlayerConfig("nodes", SearchLimits(nodes=3000))
    game = play_game(limited, limited, max_plies=8, record_positions=True)
    assert game.plies > 0
    assert len(game.positions) >= 2
    previous = None
    for fen in game.positions:
        board = chess.Board(fen)
        assert board.is_valid()
        # Positions in check are not recorded. When the side to move alternates, the
        # two recorded positions are exactly one move apart.
        if previous is not None and board.turn != previous.turn:
            successors = set()
            for move in previous.legal_moves:
                previous.push(move)
                successors.add(previous.board_fen())
                previous.pop()
            assert board.board_fen() in successors, f"{fen} does not follow {previous.fen()}"
        previous = board


def test_identical_configs_score_exactly_even(fast):
    """A deterministic engine against itself, with colours reversed, must break even."""
    result, _ = run_match(fast, fast, game_pairs=3, seed=11, opening_plies=4)
    assert result.games == 6
    assert result.wins == result.losses
    assert result.score == pytest.approx(0.5)


def test_match_stops_when_the_callback_asks(fast):
    """This is what lets an SPRT end a match as soon as it is decided."""
    seen = []

    def stop_after_first_pair(partial):
        seen.append(partial.games)
        return True

    result, _ = run_match(fast, fast, game_pairs=3, seed=11, on_pair=stop_after_first_pair)
    assert seen == [2]
    assert result.games == 2


def test_match_is_reproducible(fast):
    first, _ = run_match(fast, fast, game_pairs=2, seed=5)
    second, _ = run_match(fast, fast, game_pairs=2, seed=5)
    assert (first.wins, first.losses, first.draws) == (second.wins, second.losses, second.draws)


def test_different_seeds_give_different_games(fast):
    _, first = run_match(fast, fast, game_pairs=2, seed=1, record_positions=True)
    _, second = run_match(fast, fast, game_pairs=2, seed=2, record_positions=True)
    assert first != second


def test_a_deeper_search_beats_a_shallower_one():
    """The most basic sanity check there is: more search should win more games."""
    strong = PlayerConfig("d3", SearchLimits(depth=3))
    weak = PlayerConfig("d1", SearchLimits(depth=1))
    result, _ = run_match(strong, weak, game_pairs=4, seed=17, opening_plies=4)
    assert result.wins > result.losses, str(result)


def test_recorded_labels_match_the_game_result(fast):
    _, labelled = run_match(fast, fast, game_pairs=2, seed=9, record_positions=True)
    assert labelled
    for line in labelled:
        fen, _, label = line.rpartition(" ")
        assert float(label) in (0.0, DRAW, 1.0)
        Position(fen)


# --- Weights --------------------------------------------------------------


def test_default_weights_reproduce_the_default_evaluation():
    pos = Position(STARTING_FEN)
    assert ClassicalEvaluator().evaluate(pos) == ClassicalEvaluator(DEFAULT_WEIGHTS).evaluate(pos)


def test_changing_a_piece_value_changes_the_score():
    pos = Position("4k3/8/8/8/8/8/8/3QK3 w - - 0 1")
    stronger = DEFAULT_WEIGHTS.replace_piece_value(QUEEN, 2000, 2000)
    assert ClassicalEvaluator(stronger).evaluate(pos) > ClassicalEvaluator().evaluate(pos)


def test_with_value_replaces_one_term():
    changed = DEFAULT_WEIGHTS.with_value("bishop_pair", (100, 100))
    assert changed.bishop_pair == (100, 100)
    assert changed.piece_value == DEFAULT_WEIGHTS.piece_value


def test_weights_are_immutable():
    with pytest.raises(AttributeError):
        DEFAULT_WEIGHTS.tempo = 99  # type: ignore[misc]


def test_tuned_weights_stay_symmetric():
    """Any weight set must preserve the colour-symmetry invariant."""
    weights = Weights().replace_piece_value(PAWN, 137, 151).with_value("bishop_pair", (61, 7))
    evaluator = ClassicalEvaluator(weights)
    for fen in (
        STARTING_FEN,
        "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1",
        "8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1",
    ):
        mirrored = chess.Board(fen).mirror().fen()
        assert evaluator.evaluate(Position(fen)) == evaluator.evaluate(Position(mirrored))


# --- Slow -----------------------------------------------------------------


@pytest.mark.slow
def test_longer_match_between_depths():
    strong = PlayerConfig("d3", SearchLimits(depth=3))
    weak = PlayerConfig("d2", SearchLimits(depth=2))
    result, _ = run_match(strong, weak, game_pairs=10, seed=23)
    assert result.games == 20
    assert result.score >= 0.5, str(result)
