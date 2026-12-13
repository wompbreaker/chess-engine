// Move ordering for v6 onwards, mirroring search/ordering.py: static exchange evaluation,
// killers and history.
#pragma once

#include <array>

#include "core/position.hpp"

namespace ce {

// Midgame values for exchange arithmetic, with the king effectively priceless.
inline constexpr int SEE_VALUE[6] = {100, 320, 335, 500, 960, 20000};

int see(const Position& pos, Move move);

class OrderingTables {
public:
    static constexpr int MAX_KILLER_PLY = 130;

    OrderingTables() { clear(); }

    void clear();
    void clear_killers(int ply) {
        if (ply < MAX_KILLER_PLY) killers_[ply] = {MOVE_NONE, MOVE_NONE};
    }
    void record_cutoff(const Position& pos, Move move, int depth, int ply);
    int score(const Position& pos, Move move, int ply, Move tt_move) const;

private:
    std::array<std::array<Move, 2>, MAX_KILLER_PLY> killers_{};
    std::array<std::array<int, 4096>, 2> history_{};
};

}  // namespace ce
