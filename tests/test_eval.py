"""Evaluation tests.

Unlike move generation there is no "correct" evaluation to compare against, so these
tests check invariants and directional sanity instead: symmetry under colour reversal,
plausible value ranges, and that each term moves the score the way its name implies.

The symmetry test is the important one. Colour and sign bugs are the dominant failure
mode in evaluation code, and without it they stay invisible until the engine
inexplicably plays worse as Black.
"""

import random

import chess
import pytest

from engine.board import Position
from engine.eval import ClassicalEvaluator, Evaluator
from engine.eval.classical import is_insufficient_material
from engine.eval.psqt import PSQT
from engine.eval.terms import PHASE_WEIGHT, PIECE_VALUE, TEMPO, TOTAL_PHASE
from engine.movegen import generate_legal
from engine.types import (
    BISHOP,
    KNIGHT,
    PAWN,
    PIECE_TYPE_NB,
    QUEEN,
    ROOK,
    SQUARE_NB,
    STARTING_FEN,
)

POSITIONS = [
    STARTING_FEN,
    "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1",
    "8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1",
    "r3k2r/Pppp1ppp/1b3nbN/nP6/BBP1P3/q4N2/Pp1P2PP/R2Q1RK1 w kq - 0 1",
    "rnbq1k1r/pp1Pbppp/2p5/8/2B5/8/PPP1NnPP/RNBQK2R w KQ - 1 8",
    "r4rk1/1pp1qppp/p1np1n2/2b1p1B1/2B1P1b1/P1NP1N2/1PP1QPPP/R4RK1 w - - 0 10",
    "8/5k2/8/8/8/8/3K4/8 w - - 0 1",
    "8/5p2/8/5K2/8/8/3k4/8 w - - 0 1",
    "4k3/8/8/8/8/8/4P3/4K3 w - - 0 1",
    "2r3k1/5ppp/8/8/8/8/5PPP/2R3K1 w - - 0 1",
]


@pytest.fixture
def evaluator():
    return ClassicalEvaluator()


def mirror(fen: str) -> str:
    """Flip the board vertically and swap colours, including castling and en passant."""
    return chess.Board(fen).mirror().fen()


# --- Protocol -------------------------------------------------------------


def test_classical_evaluator_satisfies_the_protocol(evaluator):
    assert isinstance(evaluator, Evaluator)


def test_hooks_are_callable_no_ops(evaluator):
    pos = Position()
    move = generate_legal(pos)[0]
    before = evaluator.evaluate(pos)
    pos.make_move(move)
    evaluator.on_make(pos, move)
    pos.unmake_move()
    evaluator.on_unmake(pos, move)
    evaluator.reset(pos)
    assert evaluator.evaluate(pos) == before


# --- Symmetry -------------------------------------------------------------


@pytest.mark.parametrize("fen", POSITIONS)
def test_evaluation_is_colour_symmetric(fen, evaluator):
    assert evaluator.evaluate(Position(fen)) == evaluator.evaluate(Position(mirror(fen)))


def test_evaluation_is_symmetric_over_random_games(evaluator):
    """The broad net: symmetry must hold in positions no hand-written test would build."""
    rng = random.Random(7)
    checked = 0
    for _ in range(12):
        board = chess.Board()
        while not board.is_game_over() and board.fullmove_number < 60:
            board.push(rng.choice(list(board.legal_moves)))
            fen = board.fen()
            assert evaluator.evaluate(Position(fen)) == evaluator.evaluate(Position(mirror(fen))), (
                fen
            )
            checked += 1
    assert checked > 500


def test_starting_position_is_balanced(evaluator):
    assert evaluator.evaluate(Position(STARTING_FEN)) == TEMPO


def test_tempo_is_the_only_asymmetry_in_a_mirrored_position(evaluator):
    white_to_move = Position("4k3/8/8/8/8/8/8/4K3 w - - 0 1")
    black_to_move = Position("4k3/8/8/8/8/8/8/4K3 b - - 0 1")
    assert evaluator.evaluate(white_to_move) == evaluator.evaluate(black_to_move)


# --- Material -------------------------------------------------------------


@pytest.mark.parametrize(
    ("piece", "piece_type"),
    [("Q", QUEEN), ("R", ROOK), ("B", BISHOP), ("N", KNIGHT), ("P", PAWN)],
)
def test_an_extra_piece_is_worth_roughly_its_value(piece, piece_type, evaluator):
    # A rook each keeps both sides above the insufficient-material threshold, which
    # would otherwise score a lone minor as a dead draw.
    base = Position("3rk3/8/8/8/8/8/8/3RK3 w - - 0 1")
    if piece == "P":
        up = Position("3rk3/8/8/8/8/8/4P3/3RK3 w - - 0 1")
    else:
        up = Position(f"3rk3/8/8/8/8/8/8/2{piece}RK3 w - - 0 1")
    gain = evaluator.evaluate(up) - evaluator.evaluate(base)
    mg, eg = PIECE_VALUE[piece_type]
    assert min(mg, eg) - 120 < gain < max(mg, eg) + 120


def test_more_material_is_better(evaluator):
    weaker = evaluator.evaluate(Position("4k3/8/8/8/8/8/8/3QK3 w - - 0 1"))
    stronger = evaluator.evaluate(Position("4k3/8/8/8/8/8/8/2RQK3 w - - 0 1"))
    assert stronger > weaker


def test_side_to_move_sign(evaluator):
    """The same position must score opposite from the two sides' points of view."""
    white = evaluator.evaluate(Position("4k3/8/8/8/8/8/8/3QK3 w - - 0 1"))
    black = evaluator.evaluate(Position("4k3/8/8/8/8/8/8/3QK3 b - - 0 1"))
    assert white > 0 > black


# --- Phase ----------------------------------------------------------------


def test_phase_weights_sum_to_total_at_the_start():
    pos = Position(STARTING_FEN)

    phase = sum(
        PHASE_WEIGHT[pt] * (pos.pieces[0][pt].bit_count() + pos.pieces[1][pt].bit_count())
        for pt in range(PIECE_TYPE_NB)
    )
    assert phase == TOTAL_PHASE


def test_king_prefers_shelter_early_and_the_centre_late(evaluator):
    corner_mg, centre_mg = PSQT[5][6][0], PSQT[5][27][0]
    corner_eg, centre_eg = PSQT[5][6][1], PSQT[5][27][1]
    assert corner_mg > centre_mg
    assert centre_eg > corner_eg


def test_psqt_tables_are_complete():
    assert len(PSQT) == PIECE_TYPE_NB
    for table in PSQT:
        assert len(table) == SQUARE_NB
        assert all(len(entry) == 2 for entry in table)


def test_pawns_score_nothing_on_the_back_ranks():
    for square in list(range(8)) + list(range(56, 64)):
        assert PSQT[PAWN][square] == (0, 0)


# --- Positional terms -----------------------------------------------------


def test_passed_pawn_beats_a_blocked_one(evaluator):
    passed = evaluator.evaluate(Position("4k3/8/8/4P3/8/8/8/4K3 w - - 0 1"))
    blocked = evaluator.evaluate(Position("4k3/4p3/8/4P3/8/8/8/4K3 w - - 0 1"))
    assert passed > blocked


def test_advanced_passed_pawn_beats_a_backward_one(evaluator):
    far = evaluator.evaluate(Position("4k3/8/6P1/8/8/8/8/4K3 w - - 0 1"))
    near = evaluator.evaluate(Position("4k3/8/8/8/8/6P1/8/4K3 w - - 0 1"))
    assert far > near


def test_isolated_pawns_are_penalised(evaluator):
    connected = evaluator.evaluate(Position("4k3/8/8/8/8/8/3PP3/4K3 w - - 0 1"))
    isolated = evaluator.evaluate(Position("4k3/8/8/8/8/8/1P5P/4K3 w - - 0 1"))
    assert connected > isolated


def test_doubled_pawns_are_penalised(evaluator):
    # Same pawn count and same ranks in both, so only the file structure differs.
    spread = evaluator.evaluate(Position("4k3/8/8/8/8/4P3/2PP4/4K3 w - - 0 1"))
    doubled = evaluator.evaluate(Position("4k3/8/8/8/8/3P4/2PP4/4K3 w - - 0 1"))
    assert spread > doubled


def test_bishop_pair_is_a_bonus(evaluator):
    pair = evaluator.evaluate(Position("4k3/8/8/8/8/8/8/2B1KB2 w - - 0 1"))
    knights = evaluator.evaluate(Position("4k3/8/8/8/8/8/8/2B1KN2 w - - 0 1"))
    assert pair > knights


def test_rook_prefers_an_open_file(evaluator):
    # Identical material and pawn ranks; only the rook's file differs.
    open_file = evaluator.evaluate(Position("4k3/8/8/8/8/8/PP4PP/3RK3 w - - 0 1"))
    blocked = evaluator.evaluate(Position("4k3/8/8/8/8/8/PP4PP/R3K3 w - - 0 1"))
    assert open_file > blocked


def test_knight_prefers_the_centre(evaluator):
    centre = evaluator.evaluate(Position("3rk3/8/8/3N4/8/8/8/3RK3 w - - 0 1"))
    corner = evaluator.evaluate(Position("3rk3/8/8/8/8/8/8/N2RK3 w - - 0 1"))
    assert centre > corner


def test_exposed_king_is_penalised(evaluator):
    # Needs pieces on the board: shelter terms are midgame-only by design, so in a pure
    # pawn endgame they correctly vanish.
    sheltered = evaluator.evaluate(Position("r2q1rk1/5ppp/8/8/8/8/5PPP/R2Q1RK1 w - - 0 1"))
    exposed = evaluator.evaluate(Position("r2q1rk1/5ppp/8/8/8/5PPP/8/R2Q1RK1 w - - 0 1"))
    assert sheltered > exposed


def test_king_shelter_is_ignored_in_the_endgame(evaluator):
    sheltered = evaluator.evaluate(Position("6k1/5ppp/8/8/8/8/5PPP/6K1 w - - 0 1"))
    advanced = evaluator.evaluate(Position("6k1/5ppp/8/8/8/5PPP/8/6K1 w - - 0 1"))
    assert advanced >= sheltered


# --- Draws ----------------------------------------------------------------


@pytest.mark.parametrize(
    "fen",
    [
        "4k3/8/8/8/8/8/8/4K3 w - - 0 1",
        "4k3/8/8/8/8/8/8/3BK3 w - - 0 1",
        "4k3/8/8/8/8/8/8/3NK3 w - - 0 1",
        "4k3/8/8/8/8/8/8/2NNK3 w - - 0 1",
        "3bk3/8/8/8/8/8/8/3BK3 w - - 0 1",
    ],
)
def test_insufficient_material_scores_zero(fen, evaluator):
    assert is_insufficient_material(Position(fen))
    assert evaluator.evaluate(Position(fen)) == 0


@pytest.mark.parametrize(
    "fen",
    [
        STARTING_FEN,
        "4k3/8/8/8/8/8/4P3/4K3 w - - 0 1",
        "4k3/8/8/8/8/8/8/3RK3 w - - 0 1",
        "4k3/8/8/8/8/8/8/3QK3 w - - 0 1",
        "4k3/8/8/8/8/8/8/2BBK3 w - - 0 1",
    ],
)
def test_sufficient_material_is_not_a_draw(fen):
    assert not is_insufficient_material(Position(fen))


# --- Ranges and caching ---------------------------------------------------


@pytest.mark.parametrize("fen", POSITIONS)
def test_scores_stay_in_a_sane_range(fen, evaluator):
    assert abs(evaluator.evaluate(Position(fen))) < 2000


def test_pawn_cache_does_not_change_results(evaluator):
    fresh = ClassicalEvaluator()
    rng = random.Random(3)
    board = chess.Board()
    for _ in range(40):
        if board.is_game_over():
            break
        board.push(rng.choice(list(board.legal_moves)))
        pos = Position(board.fen())
        assert evaluator.evaluate(pos) == fresh.evaluate(pos)
        assert evaluator.evaluate(pos) == ClassicalEvaluator().evaluate(pos)


def test_reset_clears_the_cache(evaluator):
    pos = Position(STARTING_FEN)
    evaluator.evaluate(pos)
    assert evaluator._pawn_cache
    evaluator.reset(pos)
    assert not evaluator._pawn_cache


def test_evaluation_does_not_mutate_the_position(evaluator):
    for fen in POSITIONS:
        pos = Position(fen)
        before = pos.fen(), pos.key, pos.pawn_key
        evaluator.evaluate(pos)
        assert (pos.fen(), pos.key, pos.pawn_key) == before
