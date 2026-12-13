// v3.5's placeholder evaluation: material only, from the side to move's point of view.
#pragma once

#include "core/position.hpp"

namespace ce {

inline int material_balance(const Position& pos) {
    constexpr int MATERIAL[5] = {100, 320, 330, 500, 900};
    int score = 0;
    for (PieceType type = PAWN; type < KING; ++type) {
        score += MATERIAL[type] * popcount(pos.pieces(WHITE, type));
        score -= MATERIAL[type] * popcount(pos.pieces(BLACK, type));
    }
    return pos.side_to_move() == WHITE ? score : -score;
}

}  // namespace ce
