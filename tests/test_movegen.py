import random

import chess
import pytest

from engine.attacks import (
    KING_ATTACKS,
    KNIGHT_ATTACKS,
    PAWN_ATTACKS,
    bishop_attacks,
    queen_attacks,
    rook_attacks,
)
from engine.board import Position
from engine.move import (
    EP_CAPTURE,
    KING_CASTLE,
    MOVE_NONE,
    PROMO_CAPTURE_QUEEN,
    PROMO_QUEEN,
    QUEEN_CASTLE,
    QUIET,
    is_capture,
    is_castling,
    is_en_passant,
    is_promotion,
    make_move,
    move_flags,
    move_origin,
    move_target,
    move_to_uci,
    promotion_type,
)
from engine.movegen import (
    generate_legal,
    generate_legal_captures,
    generate_pseudo_legal,
    is_checkmate,
    is_stalemate,
    move_from_uci,
)
from engine.types import (
    A1,
    E1,
    E8,
    G1,
    H8,
    QUEEN,
    STARTING_FEN,
    square_from_name,
)

POSITIONS = [
    STARTING_FEN,
    # Kiwipete: castling, pins, promotions, en passant all in one.
    "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1",
    "8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1",
    "r3k2r/Pppp1ppp/1b3nbN/nP6/BBP1P3/q4N2/Pp1P2PP/R2Q1RK1 w kq - 0 1",
    "rnbq1k1r/pp1Pbppp/2p5/8/2B5/8/PPP1NnPP/RNBQK2R w KQ - 1 8",
    "r4rk1/1pp1qppp/p1np1n2/2b1p1B1/2B1P1b1/P1NP1N2/1PP1QPPP/R4RK1 w - - 0 10",
    "rnbqkbnr/ppp1pppp/8/3pP3/8/8/PPPP1PPP/RNBQKBNR w KQkq d6 0 2",
    "8/8/8/2k5/2pP4/8/B7/4K3 b - d3 0 3",
    "4k3/8/8/8/8/8/6p1/4K2R b K - 0 1",
    "8/P1k5/K7/8/8/8/8/6B1 w - - 0 1",
]


def uci_set(pos):
    return sorted(move_to_uci(m) for m in generate_legal(pos))


def reference_set(board):
    return sorted(m.uci() for m in board.legal_moves)


# --- Move encoding --------------------------------------------------------


def test_move_encoding_round_trips():
    for origin in range(64):
        for target in range(64):
            for flags in range(16):
                move = make_move(origin, target, flags)
                assert move_origin(move) == origin
                assert move_target(move) == target
                assert move_flags(move) == flags
                assert 0 <= move <= 0xFFFF


def test_move_flag_predicates():
    quiet = make_move(E1, G1, QUIET)
    assert not is_capture(quiet)
    assert not is_promotion(quiet)
    assert not is_castling(quiet)

    castle = make_move(E1, G1, KING_CASTLE)
    assert is_castling(castle)
    assert not is_capture(castle)
    assert is_castling(make_move(E1, square_from_name("c1"), QUEEN_CASTLE))

    ep = make_move(A1, H8, EP_CAPTURE)
    assert is_en_passant(ep)
    assert is_capture(ep)
    assert not is_promotion(ep)

    promo = make_move(square_from_name("a7"), square_from_name("a8"), PROMO_QUEEN)
    assert is_promotion(promo)
    assert not is_capture(promo)
    assert promotion_type(promo) == QUEEN

    promo_capture = make_move(square_from_name("a7"), square_from_name("b8"), PROMO_CAPTURE_QUEEN)
    assert is_promotion(promo_capture)
    assert is_capture(promo_capture)
    assert promotion_type(promo_capture) == QUEEN


def test_move_to_uci():
    assert move_to_uci(make_move(E1, E8)) == "e1e8"
    assert move_to_uci(make_move(square_from_name("a7"), square_from_name("a8"), PROMO_QUEEN)) == (
        "a7a8q"
    )
    assert move_to_uci(MOVE_NONE) == "0000"


# --- Attacks --------------------------------------------------------------


@pytest.mark.parametrize("fen", POSITIONS)
def test_slider_attacks_match_python_chess(fen):
    """Drop a slider on every square of a real occupancy and compare attack sets."""
    pos = Position(fen)
    for piece_type, generator in (
        (chess.ROOK, rook_attacks),
        (chess.BISHOP, bishop_attacks),
        (chess.QUEEN, queen_attacks),
    ):
        for square in range(64):
            board = chess.Board(fen)
            board.set_piece_at(square, chess.Piece(piece_type, chess.WHITE))
            occupied = pos.occupied_all | (1 << square)
            assert generator(square, occupied) == int(board.attacks_mask(square)), (
                f"{chess.piece_name(piece_type)} on {chess.square_name(square)} in {fen}"
            )


def test_leaper_attacks_match_python_chess():
    for square in range(64):
        board = chess.Board(None)
        board.set_piece_at(square, chess.Piece(chess.KNIGHT, chess.WHITE))
        assert KNIGHT_ATTACKS[square] == int(board.attacks_mask(square))
        board.set_piece_at(square, chess.Piece(chess.KING, chess.WHITE))
        assert KING_ATTACKS[square] == int(board.attacks_mask(square))
        for color, index in ((chess.WHITE, 0), (chess.BLACK, 1)):
            board.set_piece_at(square, chess.Piece(chess.PAWN, color))
            # python-chess includes pushes in attacks_mask only for pawns it can move.
            expected = int(chess.BB_PAWN_ATTACKS[color][square])
            assert PAWN_ATTACKS[index][square] == expected


@pytest.mark.parametrize("fen", POSITIONS)
def test_attackers_to_matches_python_chess(fen):
    pos = Position(fen)
    board = chess.Board(fen)
    for square in range(64):
        expected = int(board.attackers_mask(chess.WHITE, square)) | int(
            board.attackers_mask(chess.BLACK, square)
        )
        assert pos.attackers_to(square) == expected
        assert pos.is_attacked_by(square, 0) == bool(board.attackers_mask(chess.WHITE, square))
        assert pos.is_attacked_by(square, 1) == bool(board.attackers_mask(chess.BLACK, square))


@pytest.mark.parametrize("fen", POSITIONS)
def test_in_check_matches_python_chess(fen):
    assert Position(fen).in_check() == chess.Board(fen).is_check()


# --- Move generation ------------------------------------------------------


@pytest.mark.parametrize("fen", POSITIONS)
def test_legal_moves_match_python_chess(fen):
    assert uci_set(Position(fen)) == reference_set(chess.Board(fen))


@pytest.mark.parametrize("fen", POSITIONS)
def test_pseudo_legal_is_a_superset_of_legal(fen):
    pos = Position(fen)
    pseudo = {move_to_uci(m) for m in generate_pseudo_legal(pos)}
    assert set(uci_set(pos)) <= pseudo


@pytest.mark.parametrize("fen", POSITIONS)
def test_capture_generation_is_a_subset_of_legal(fen):
    pos = Position(fen)
    board = chess.Board(fen)
    captures = {move_to_uci(m) for m in generate_legal_captures(pos)}
    assert captures <= set(uci_set(pos))
    expected = {
        m.uci() for m in board.legal_moves if board.is_capture(m) or m.promotion is not None
    }
    # Quiescence wants captures and promotions; quiet under-promotions are included too.
    assert captures == expected


def test_checkmate_and_stalemate():
    assert is_checkmate(Position("rnb1kbnr/pppp1ppp/8/4p3/6Pq/5P2/PPPPP2P/RNBQKBNR w KQkq - 1 3"))
    assert is_stalemate(Position("7k/5Q2/6K1/8/8/8/8/8 b - - 0 1"))
    assert not is_checkmate(Position(STARTING_FEN))
    assert not is_stalemate(Position(STARTING_FEN))


# --- Make and unmake ------------------------------------------------------


@pytest.mark.parametrize("fen", POSITIONS)
def test_make_unmake_restores_position_exactly(fen):
    pos = Position(fen)
    before_fen = pos.fen()
    before_key = pos.key
    before_pawn_key = pos.pawn_key
    for move in generate_legal(pos):
        pos.make_move(move)
        assert (pos.key, pos.pawn_key) == pos.compute_keys(), move_to_uci(move)
        pos.unmake_move()
        assert pos.fen() == before_fen, move_to_uci(move)
        assert pos.key == before_key
        assert pos.pawn_key == before_pawn_key
        assert pos.occupied[0] & pos.occupied[1] == 0


@pytest.mark.parametrize("fen", POSITIONS)
def test_make_move_matches_python_chess(fen):
    pos = Position(fen)
    for move in generate_legal(pos):
        board = chess.Board(fen)
        board.push_uci(move_to_uci(move))
        pos.make_move(move)
        assert pos.fen() == board.fen(), move_to_uci(move)
        pos.unmake_move()


def test_null_move_round_trip():
    pos = Position(POSITIONS[1])
    before = pos.fen()
    before_key = pos.key
    pos.make_null_move()
    assert pos.side_to_move == 1
    assert (pos.key, pos.pawn_key) == pos.compute_keys()
    pos.unmake_null_move()
    assert pos.fen() == before
    assert pos.key == before_key


def test_castling_moves_the_rook():
    pos = Position("r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1")
    pos.make_move(move_from_uci(pos, "e1g1"))
    assert pos.fen().startswith("r3k2r/8/8/8/8/8/8/R4RK1")
    assert pos.castling_rights == 0b1100
    pos.unmake_move()
    assert pos.fen() == "r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1"

    pos.make_move(move_from_uci(pos, "e1c1"))
    assert pos.fen().startswith("r3k2r/8/8/8/8/8/8/2KR3R")
    pos.unmake_move()
    assert pos.fen() == "r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1"


def test_castling_blocked_through_check():
    # The rook on f8 attacks f1, which the king would cross, so only queenside is legal.
    pos = Position("4kr2/8/8/8/8/8/8/R3K2R w KQ - 0 1")
    assert "e1g1" not in uci_set(pos)
    assert "e1c1" in uci_set(pos)


def test_castling_illegal_while_in_check():
    pos = Position("4k3/8/8/8/8/8/5q2/R3K2R w KQ - 0 1")
    assert pos.in_check()
    assert "e1g1" not in uci_set(pos)
    assert "e1c1" not in uci_set(pos)


def test_en_passant_capture_removes_the_right_pawn():
    pos = Position("rnbqkbnr/ppp1pppp/8/3pP3/8/8/PPPP1PPP/RNBQKBNR w KQkq d6 0 2")
    pos.make_move(move_from_uci(pos, "e5d6"))
    assert pos.piece_on[square_from_name("d5")] == 12
    assert pos.piece_on[square_from_name("d6")] == 0
    assert (pos.key, pos.pawn_key) == pos.compute_keys()
    pos.unmake_move()
    assert pos.fen() == "rnbqkbnr/ppp1pppp/8/3pP3/8/8/PPPP1PPP/RNBQKBNR w KQkq d6 0 2"


def test_rook_capture_clears_castling_rights():
    pos = Position("r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1")
    pos.make_move(move_from_uci(pos, "a1a8"))
    # a1 loses white's queenside, a8 loses black's; both kingside rights survive.
    assert pos.castling_rights == 0b0101
    pos.unmake_move()
    assert pos.castling_rights == 0b1111


def test_promotion_generates_all_four_pieces():
    pos = Position("8/P7/8/8/8/8/8/K6k w - - 0 1")
    promotions = {m for m in uci_set(pos) if m.startswith("a7a8")}
    assert promotions == {"a7a8q", "a7a8r", "a7a8b", "a7a8n"}


# --- Differential fuzz ----------------------------------------------------


@pytest.mark.parametrize("seed", [0, 1, 2])
def test_random_games_match_python_chess(seed):
    rng = random.Random(seed)
    for _ in range(12):
        board = chess.Board()
        pos = Position()
        while not board.is_game_over(claim_draw=False) and board.fullmove_number < 80:
            assert uci_set(pos) == reference_set(board), board.fen()
            assert pos.fen() == board.fen()
            assert (pos.key, pos.pawn_key) == pos.compute_keys()
            uci = rng.choice(reference_set(board))
            pos.make_move(move_from_uci(pos, uci))
            board.push_uci(uci)


@pytest.mark.slow
def test_deep_random_game_fuzz():
    rng = random.Random(1234)
    for _ in range(150):
        board = chess.Board()
        pos = Position()
        while not board.is_game_over(claim_draw=False) and board.fullmove_number < 120:
            assert uci_set(pos) == reference_set(board), board.fen()
            uci = rng.choice(reference_set(board))
            pos.make_move(move_from_uci(pos, uci))
            board.push_uci(uci)
