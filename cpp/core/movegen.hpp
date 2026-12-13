// Pseudo-legal move generation plus a legality filter, mirroring src/engine/movegen.py.
//
// The generation order is identical to the Python engine's. Move ordering is a stable
// sort, so ties keep generation order, and search node counts depend on it.
#pragma once

#include <array>
#include <string>
#include <vector>

#include "core/position.hpp"

namespace ce {

struct MoveList {
    std::array<Move, 512> moves;
    int size = 0;

    void push(Move move) { moves[size++] = move; }
    Move* begin() { return moves.data(); }
    Move* end() { return moves.data() + size; }
    const Move* begin() const { return moves.data(); }
    const Move* end() const { return moves.data() + size; }
};

void generate_pseudo_legal(const Position& pos, MoveList& moves);
// Captures and promotions only, for quiescence search.
void generate_pseudo_legal_captures(const Position& pos, MoveList& moves);

std::vector<Move> generate_legal(Position& pos);
bool has_legal_moves(Position& pos);

// Resolve a UCI move string against the legal moves; throws FenError like the Python
// engine's ValueError.
Move move_from_uci(Position& pos, const std::string& text);

}  // namespace ce
