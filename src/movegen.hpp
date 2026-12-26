// Pseudo-legal move generation plus a legality filter.
//
// Move ordering is a stable sort, so ties keep generation order: changing the order here
// changes search node counts.
#pragma once

#include <array>
#include <string>
#include <vector>

#include "position.hpp"

namespace ce {

struct MoveList {
    static constexpr int CAPACITY = 512;

    std::array<Move, CAPACITY> moves;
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

// Resolve a UCI move string against the legal moves; throws FenError
// if there is no such move.
Move move_from_uci(Position& pos, const std::string& text);

}  // namespace ce
