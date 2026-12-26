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
    const Color us = pos.side_to_move();
    MoveList moves;
    generate_pseudo_legal(pos, moves);
    std::uint64_t total = 0;
    for (const Move move : moves)
    {
        pos.make_move(move);
        if (!pos.is_attacked_by(pos.king_square(us), us ^ 1))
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
    const Color us = pos.side_to_move();
    MoveList moves;
    generate_pseudo_legal(pos, moves);
    for (const Move move : moves)
    {
        pos.make_move(move);
        if (!pos.is_attacked_by(pos.king_square(us), us ^ 1))
        {
            counts[move_to_uci(move)] = depth == 1 ? 1 : perft(pos, depth - 1);
        }
        pos.unmake_move();
    }
    return counts;
}

}  // namespace ce
