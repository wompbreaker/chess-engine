// Core types and constants, mirroring src/engine/types.py.
//
// Squares are LERF (A1 = 0, H8 = 63). Colours, piece types, pieces and squares are plain
// integers with the same values as the Python engine, so tables and encodings carry
// across unchanged.
#pragma once

#include <array>
#include <cstdint>
#include <string>
#include <string_view>

namespace ce {

using Bitboard = std::uint64_t;
using Key = std::uint64_t;
using Move = std::uint16_t;
using Color = int;
using PieceType = int;
using Piece = int;
using Square = int;

inline constexpr Color WHITE = 0;
inline constexpr Color BLACK = 1;
inline constexpr int COLOR_NB = 2;

inline constexpr PieceType PAWN = 0;
inline constexpr PieceType KNIGHT = 1;
inline constexpr PieceType BISHOP = 2;
inline constexpr PieceType ROOK = 3;
inline constexpr PieceType QUEEN = 4;
inline constexpr PieceType KING = 5;
inline constexpr int PIECE_TYPE_NB = 6;

inline constexpr Piece NO_PIECE = 12;
inline constexpr int PIECE_NB = 13;

inline constexpr int SQUARE_NB = 64;
inline constexpr Square NO_SQUARE = 64;

inline constexpr std::string_view PIECE_TO_CHAR = "PNBRQKpnbrqk.";

inline constexpr int WHITE_OO = 1;
inline constexpr int WHITE_OOO = 2;
inline constexpr int BLACK_OO = 4;
inline constexpr int BLACK_OOO = 8;
inline constexpr int ANY_CASTLING = 15;
inline constexpr int CASTLING_NB = 16;

inline constexpr Square A1 = 0, C1 = 2, D1 = 3, E1 = 4, F1 = 5, G1 = 6, H1 = 7;
inline constexpr Square A8 = 56, C8 = 58, D8 = 59, E8 = 60, F8 = 61, G8 = 62, H8 = 63;

inline constexpr const char* STARTING_FEN =
    "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";

constexpr Piece make_piece(Color color, PieceType type) { return color * PIECE_TYPE_NB + type; }
constexpr Color color_of(Piece piece) { return piece / PIECE_TYPE_NB; }
constexpr PieceType type_of(Piece piece) { return piece % PIECE_TYPE_NB; }

constexpr int file_of(Square square) { return square & 7; }
constexpr int rank_of(Square square) { return square >> 3; }
constexpr int relative_rank(Color color, Square square) { return (square >> 3) ^ (color * 7); }

// Rights surviving a move that touches each square, as an AND mask.
inline constexpr std::array<int, SQUARE_NB> CASTLING_MASK = [] {
    std::array<int, SQUARE_NB> mask{};
    mask.fill(ANY_CASTLING);
    mask[E1] &= ~(WHITE_OO | WHITE_OOO);
    mask[E8] &= ~(BLACK_OO | BLACK_OOO);
    mask[H1] &= ~WHITE_OO;
    mask[A1] &= ~WHITE_OOO;
    mask[H8] &= ~BLACK_OO;
    mask[A8] &= ~BLACK_OOO;
    return mask;
}();

std::string square_name(Square square);
std::string castling_rights_to_string(int rights);

}  // namespace ce
