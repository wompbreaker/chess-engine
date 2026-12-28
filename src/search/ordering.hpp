/**
 * @file ordering.hpp
 * @brief Move ordering: static exchange evaluation, killers, history and the move picker.
 */
#pragma once

#include <array>
#include <cstdint>
#include <span>

#include "movegen.hpp"
#include "position.hpp"

namespace ce
{

// Midgame values for exchange arithmetic, with the king effectively priceless.
inline constexpr int SEE_VALUE[PIECE_TYPE_NB] = {100, 320, 335, 500, 960, 20000};

int see(const Position& pos, Move move);

struct MoveScore
{
    int value;
    // The capture looks unfavourable. If see() confirms that, it belongs after the quiet moves.
    bool check_exchange = false;
};

class OrderingTables
{
public:
    static constexpr int MAX_KILLER_PLY = 130;

    OrderingTables() { clear(); }

    void clear();
    void clear_killers(int ply)
    {
        if (ply < MAX_KILLER_PLY)
        {
            killers_[ply] = {MOVE_NONE, MOVE_NONE};
        }
    }
    // A quiet move caused a cutoff, after the quiet moves in `failed` did not.
    void record_cutoff(const Position& pos, Move move, std::span<const Move> failed, int depth,
                       int ply);
    MoveScore score(const Position& pos, Move move, int ply, Move tt_move) const;

private:
    std::array<std::array<Move, 2>, MAX_KILLER_PLY> killers_{};
    // How well quiet moves have done, by [side][origin and target].
    std::array<std::array<int, SQUARE_NB * SQUARE_NB>, COLOR_NB> history_{};
};

// Hands out moves from best to worst, finding each one only when it is asked for: most nodes
// are cut off after a move or two. Moves with equal scores keep their generation order.
//
// Every move is scored up front, because searching one changes the killers and the history.
// Exchanges depend only on the position, so they wait until a capture's turn comes. The
// position must be the same at every call.
class MovePicker
{
public:
    MovePicker(const Position& pos, const OrderingTables& ordering, std::span<const Move> moves,
               int ply, Move tt_move);

    // MOVE_NONE when there are no moves left. Captures that lose material come last.
    Move next();
    // The same without evaluating exchanges, for a caller that does so itself.
    Move next_unchecked();

private:
    std::uint64_t take_best();

    const Position& pos_;
    // Each entry sorts by score, then by generation order, so moving entries around is harmless.
    std::array<std::uint64_t, MoveList::CAPACITY> entries_;
    int count_ = 0;
};

}  // namespace ce
