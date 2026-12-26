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

inline constexpr int QUIET = 0;
inline constexpr int DOUBLE_PUSH = 1;
inline constexpr int KING_CASTLE = 2;
inline constexpr int QUEEN_CASTLE = 3;
inline constexpr int CAPTURE = 4;
inline constexpr int EP_CAPTURE = 5;
inline constexpr int PROMO_KNIGHT = 8;
inline constexpr int PROMO_CAPTURE_KNIGHT = 12;

inline constexpr int CAPTURE_BIT = 4;
inline constexpr int PROMOTION_BIT = 8;

inline constexpr Move MOVE_NONE = 0;

constexpr Move make_move(Square origin, Square target, int flags = QUIET)
{
    return static_cast<Move>(origin | (target << 6) | (flags << 12));
}
constexpr Square move_origin(Move move) { return move & 0x3F; }
constexpr Square move_target(Move move) { return (move >> 6) & 0x3F; }
constexpr int move_flags(Move move) { return move >> 12; }

// Long algebraic notation, e.g. e2e4 or e7e8q; 0000 for MOVE_NONE.
std::string move_to_uci(Move move);

}  // namespace ce
