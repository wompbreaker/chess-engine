import chess
import pytest

from engine.board import Position
from engine.types import (
    BLACK,
    KING,
    NO_PIECE,
    NO_SQUARE,
    PAWN,
    ROOK,
    STARTING_FEN,
    WHITE,
    WHITE_KING,
    WHITE_PAWN,
    square_from_name,
)

FENS = [
    STARTING_FEN,
    "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1",
    "8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1",
    "r3k2r/Pppp1ppp/1b3nbN/nP6/BBP1P3/q4N2/Pp1P2PP/R2Q1RK1 w kq - 0 1",
    "rnbq1k1r/pp1Pbppp/2p5/8/2B5/8/PPP1NnPP/RNBQK2R w KQ - 1 8",
    "r4rk1/1pp1qppp/p1np1n2/2b1p1B1/2B1P1b1/P1NP1N2/1PP1QPPP/R4RK1 w - - 0 10",
    "rnbqkbnr/ppp1pppp/8/3pP3/8/8/PPPP1PPP/RNBQKBNR w KQkq d6 0 2",
    "8/8/8/8/8/8/8/K6k w - - 99 150",
]


@pytest.mark.parametrize("fen", FENS)
def test_fen_round_trip(fen):
    assert Position(fen).fen() == fen


@pytest.mark.parametrize("fen", FENS)
def test_board_matches_python_chess(fen):
    pos = Position(fen)
    reference = chess.Board(fen)
    for square in range(64):
        ref_piece = reference.piece_at(square)
        if ref_piece is None:
            assert pos.piece_on[square] == NO_PIECE
        else:
            assert pos.piece_on[square] == (
                (0 if ref_piece.color == chess.WHITE else 6) + ref_piece.piece_type - 1
            )


@pytest.mark.parametrize("fen", FENS)
def test_bitboards_agree_with_piece_array(fen):
    pos = Position(fen)
    for square in range(64):
        piece = pos.piece_on[square]
        for color in (WHITE, BLACK):
            for piece_type in range(6):
                occupied = pos.pieces[color][piece_type] >> square & 1
                assert occupied == (1 if piece == color * 6 + piece_type else 0)
    assert pos.occupied_all == pos.occupied[WHITE] | pos.occupied[BLACK]
    assert pos.occupied[WHITE] & pos.occupied[BLACK] == 0


@pytest.mark.parametrize("fen", FENS)
def test_incremental_keys_match_full_recompute(fen):
    pos = Position(fen)
    assert (pos.key, pos.pawn_key) == pos.compute_keys()


def test_starting_position_fields():
    pos = Position.starting()
    assert pos.side_to_move == WHITE
    assert pos.castling_rights == 0b1111
    assert pos.ep_square == NO_SQUARE
    assert pos.halfmove_clock == 0
    assert pos.fullmove_number == 1
    assert pos.king_square(WHITE) == square_from_name("e1")
    assert pos.king_square(BLACK) == square_from_name("e8")
    assert pos.piece_type_bb(PAWN).bit_count() == 16
    assert pos.piece_type_bb(ROOK).bit_count() == 4
    assert pos.empty_bb().bit_count() == 32


def test_fen_without_clocks_defaults_them():
    pos = Position("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq -")
    assert pos.halfmove_clock == 0
    assert pos.fullmove_number == 1


@pytest.mark.parametrize(
    "fen",
    [
        "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBN w KQkq - 0 1",
        "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNRR w KQkq - 0 1",
        "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP w KQkq - 0 1",
        "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR x KQkq - 0 1",
        "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq",
        "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w XQkq - 0 1",
        "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq z9 0 1",
    ],
)
def test_malformed_fen_rejected(fen):
    with pytest.raises(ValueError):  # noqa: PT011
        Position(fen)


def test_put_remove_move_piece_keep_state_consistent():
    pos = Position("8/8/8/8/8/8/8/K6k w - - 0 1")
    baseline_key = pos.key

    pos.put_piece(WHITE_PAWN, square_from_name("e2"))
    assert pos.piece_on[square_from_name("e2")] == WHITE_PAWN
    assert (pos.key, pos.pawn_key) == pos.compute_keys()

    pos.move_piece(square_from_name("e2"), square_from_name("e4"))
    assert pos.piece_on[square_from_name("e2")] == NO_PIECE
    assert pos.piece_on[square_from_name("e4")] == WHITE_PAWN
    assert (pos.key, pos.pawn_key) == pos.compute_keys()

    pos.remove_piece(square_from_name("e4"))
    assert pos.key == baseline_key
    assert pos.pawn_key == 0
    assert pos.occupied_all.bit_count() == 2


def test_move_piece_updates_king_square():
    pos = Position("8/8/8/8/8/8/8/K6k w - - 0 1")
    assert pos.piece_on[square_from_name("a1")] == WHITE_KING
    pos.move_piece(square_from_name("a1"), square_from_name("b2"))
    assert pos.king_square(WHITE) == square_from_name("b2")
    assert pos.pieces[WHITE][KING] == 1 << square_from_name("b2")


def test_copy_is_independent():
    pos = Position.starting()
    clone = pos.copy()
    clone.remove_piece(square_from_name("e2"))
    assert pos.piece_on[square_from_name("e2")] == WHITE_PAWN
    assert pos.fen() == STARTING_FEN
    assert clone.key != pos.key
