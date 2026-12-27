/**
 * @file types.hpp
 * @brief Core types and constants.
 *
 * Squares are LERF (A1 = 0, H8 = 63). Colours, piece types, pieces and squares are plain
 * integers, so they index tables directly.
 */
#pragma once

#include <cstdint>
#include <string>
#include <string_view>

namespace ce
{

using Bitboard = std::uint64_t;
using Key = std::uint64_t;
using Move = std::uint16_t;
using Color = int;
using PieceType = int;
using Piece = int;
using Square = int;

inline constexpr Color WHITE = 0;
inline constexpr Color BLACK = 1;
inline constexpr int COLOR_NB = 2;  // number of colors

inline constexpr PieceType PAWN = 0;
inline constexpr PieceType KNIGHT = 1;
inline constexpr PieceType BISHOP = 2;
inline constexpr PieceType ROOK = 3;
inline constexpr PieceType QUEEN = 4;
inline constexpr PieceType KING = 5;
inline constexpr int PIECE_TYPE_NB = 6;  // number of piece types

inline constexpr Piece NO_PIECE = 12;  // empty square
inline constexpr int PIECE_NB = 13;    // number of all pieces (white + black)

// A square's low bits hold its file and the bits above them its rank.
inline constexpr int FILE_BITS = 3;
inline constexpr int FILE_NB = 1 << FILE_BITS;
inline constexpr int FILE_MASK = FILE_NB - 1;
inline constexpr int RANK_NB = 8;
inline constexpr int LAST_RANK = RANK_NB - 1;

inline constexpr int SQUARE_NB = FILE_NB * RANK_NB;
inline constexpr Square NO_SQUARE = 64;

/**
 * Piece mapping
 * - white pieces: PNBRQK
 * - black pieces: pnbrqk
 * - empty square: .
 */
inline constexpr std::string_view PIECE_TO_CHAR = "PNBRQKpnbrqk.";

// white's short (OO) and long castle (OOO)
inline constexpr int WHITE_OO = 1;   // 0001
inline constexpr int WHITE_OOO = 2;  // 0010
// black's short (OO) and long castle (OOO)
inline constexpr int BLACK_OO = 4;       // 0100
inline constexpr int BLACK_OOO = 8;      // 1000
inline constexpr int ANY_CASTLING = 15;  // 1111
inline constexpr int CASTLING_NB = 16;   // number of castling combinations

/**
 * 8 | 56 57 58 59 60 61 62 63
 *   | ...
 * 2 |  8  9 10 11 12 13 14 15
 * 1 |  0  1  2  3  4  5  6  7
 *      a  b  c  d  e  f  g  h
 */
inline constexpr Square A1 = 0;
inline constexpr Square C1 = 2;
inline constexpr Square D1 = 3;
inline constexpr Square E1 = 4;
inline constexpr Square F1 = 5;
inline constexpr Square G1 = 6;
inline constexpr Square H1 = 7;
inline constexpr Square A8 = 56;
inline constexpr Square C8 = 58;
inline constexpr Square D8 = 59;
inline constexpr Square E8 = 60;
inline constexpr Square F8 = 61;
inline constexpr Square G8 = 62;
inline constexpr Square H8 = 63;

inline constexpr const char* STARTING_FEN =
    "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";

constexpr Piece make_piece(Color color, PieceType type) { return color * PIECE_TYPE_NB + type; }
constexpr Color color_of(Piece piece) { return piece / PIECE_TYPE_NB; }
constexpr PieceType type_of(Piece piece) { return piece % PIECE_TYPE_NB; }

constexpr Square make_square(int file, int rank) { return rank * FILE_NB + file; }
constexpr int file_of(Square square) { return square & FILE_MASK; }
constexpr int rank_of(Square square) { return square >> FILE_BITS; }
// The same file on the opposite rank, e.g. e2 and e7. The XOR flips the rank bits only.
constexpr Square flip_rank(Square square) { return square ^ (LAST_RANK << FILE_BITS); }
// The rank as that side sees it, 0 being its own back rank. The XOR flips the rank for Black.
constexpr int relative_rank(Color color, Square square)
{
    return rank_of(square) ^ (color * LAST_RANK);
}
// The step from a square to the one in front of it, as that side's pawns move.
constexpr int pawn_push(Color color) { return color == WHITE ? FILE_NB : -FILE_NB; }

std::string square_name(Square square);

}  // namespace ce
