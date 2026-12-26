/**
 * @file perft.cpp
 * @brief Leaf-node counting, in total and per root move.
 */

#include "perft.hpp"

#include "movegen.hpp"

namespace ce
{

std::uint64_t perft(Position& pos, int depth)
{
    if (depth <= 0)
    {
        return 1;
    }
    MoveList moves;
    generate_pseudo_legal(pos, moves);
    std::uint64_t total = 0;
    for (const Move move : moves)
    {
        pos.make_move(move);
        if (!pos.left_king_in_check())
        {
            total += depth == 1 ? 1 : perft(pos, depth - 1);
        }
        pos.unmake_move();
    }
    return total;
}

std::map<std::string, std::uint64_t> divide(Position& pos, int depth)
{
    std::map<std::string, std::uint64_t> counts;
    if (depth <= 0)
    {
        return counts;
    }
    for (const Move move : generate_legal(pos))
    {
        pos.make_move(move);
        counts[move_to_uci(move)] = perft(pos, depth - 1);
        pos.unmake_move();
    }
    return counts;
}

}  // namespace ce
