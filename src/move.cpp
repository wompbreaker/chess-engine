/**
 * @file move.cpp
 * @brief UCI move strings.
 */

#include "move.hpp"

namespace ce
{

std::string move_to_uci(Move move)
{
    if (move == MOVE_NONE)
    {
        return "0000";
    }
    std::string text = square_name(move_origin(move)) + square_name(move_target(move));
    if (move_flags(move) & PROMOTION_BIT)
    {
        text += "nbrq"[move_flags(move) & PROMOTION_PIECE_MASK];
    }
    return text;
}

}  // namespace ce
