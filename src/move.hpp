/**
 * @file move.hpp
 * @brief The 16-bit move encoding.
 *
 * Bits 0-5 origin, bits 6-11 target, bits 12-15 flags.
 */
#pragma once

#include <string>

#include "types.hpp"

namespace ce
{
// bit:  15 14 13 12 | 11 10 9 8 7 6 | 5 4 3 2 1 0
//          flags    |    target     |   origin

// type of move (4-bit flags)
using MoveFlags = int;

inline constexpr MoveFlags QUIET = 0;
inline constexpr MoveFlags DOUBLE_PUSH = 1;
inline constexpr MoveFlags KING_CASTLE = 2;
inline constexpr MoveFlags QUEEN_CASTLE = 3;
inline constexpr MoveFlags CAPTURE = 4;
inline constexpr MoveFlags EP_CAPTURE = 5;
// The low two bits of a promotion select the piece, in PieceType order from the knight.
inline constexpr MoveFlags PROMO_KNIGHT = 8;           // 1000
inline constexpr MoveFlags PROMO_BISHOP = 9;           // 1001
inline constexpr MoveFlags PROMO_ROOK = 10;            // 1010
inline constexpr MoveFlags PROMO_QUEEN = 11;           // 1011
inline constexpr MoveFlags PROMO_CAPTURE_KNIGHT = 12;  // 1100
inline constexpr MoveFlags PROMO_CAPTURE_BISHOP = 13;  // 1101
inline constexpr MoveFlags PROMO_CAPTURE_ROOK = 14;    // 1110
inline constexpr MoveFlags PROMO_CAPTURE_QUEEN = 15;   // 1111

inline constexpr MoveFlags CAPTURE_BIT = 4;           // 0100
inline constexpr MoveFlags PROMOTION_BIT = 8;         // 1000
inline constexpr MoveFlags PROMOTION_PIECE_MASK = 3;  // 0011

inline constexpr Move MOVE_NONE = 0;  // no move

inline constexpr int SQUARE_BITS = 6;
inline constexpr int SQUARE_MASK = (1 << SQUARE_BITS) - 1;  // 111111
inline constexpr int TARGET_SHIFT = SQUARE_BITS;
inline constexpr int FLAGS_SHIFT = 2 * SQUARE_BITS;

constexpr Move encode_move(Square origin, Square target, MoveFlags flags = QUIET)
{
    return static_cast<Move>(origin | (target << TARGET_SHIFT) | (flags << FLAGS_SHIFT));
}
constexpr Square move_origin(Move move) { return move & SQUARE_MASK; }
constexpr Square move_target(Move move) { return (move >> TARGET_SHIFT) & SQUARE_MASK; }
constexpr MoveFlags move_flags(Move move) { return move >> FLAGS_SHIFT; }

// Long algebraic notation, e.g. e2e4 or e7e8q; 0000 for MOVE_NONE.
std::string move_to_uci(Move move);

}  // namespace ce
