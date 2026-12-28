/**
 * @file ordering.hpp
 * @brief Move ordering: static exchange evaluation, killers, history and the move picker.
 */
#pragma once

#include <array>
#include <cstdint>
#include <span>
#include <vector>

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

// A piece and a square as one index. NO_PIECE stands for a move that does not exist.
inline constexpr int PIECE_SQUARE_NB = PIECE_NB * SQUARE_NB;

// How well quiet moves have done after one earlier move, by moving piece and target.
using ContinuationTable = std::array<std::int16_t, PIECE_SQUARE_NB>;

class OrderingTables
{
public:
    static constexpr int MAX_KILLER_PLY = 130;

    // The tables that follow the opponent's last move and this side's move before it, by index.
    using Continuations = std::array<int, 2>;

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
    static Continuations continuations(const Position& pos);
    // How well a quiet move has done, in general and after the moves before it. Zero is neutral.
    int history(const Position& pos, Move move, const Continuations& continuations) const;
    // `continuations` belongs to the position, so that it is looked up once for all its moves.
    MoveScore score(const Position& pos, Move move, int ply, Move tt_move,
                    const Continuations& continuations) const;

private:
    std::array<std::array<Move, 2>, MAX_KILLER_PLY> killers_{};
    // How well quiet moves have done, by [side][origin and target].
    std::array<std::array<int, SQUARE_NB * SQUARE_NB>, COLOR_NB> history_{};
    // By [piece and target of the earlier move]. Moves by either side share the tables, because the
    // colour of the moving piece keeps their scores apart.
    std::vector<ContinuationTable> continuation_ = std::vector<ContinuationTable>(PIECE_SQUARE_NB);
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
