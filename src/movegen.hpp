/**
 * @file movegen.hpp
 * @brief Pseudo-legal move generation plus a legality filter.
 *
 * Move ordering is a stable sort, so ties keep generation order: changing the order here
 * changes search node counts.
 */
#pragma once

#include <array>
#include <string>
#include <vector>

#include "position.hpp"

namespace ce
{

// The moves of one position, kept in place: search makes one at every node.
class MoveList
{
public:
    static constexpr int CAPACITY = 512;

    void push(Move move) { moves_[size_++] = move; }
    void clear() { size_ = 0; }
    int size() const { return size_; }
    Move operator[](int index) const { return moves_[index]; }
    const Move* begin() const { return moves_.data(); }
    const Move* end() const { return moves_.data() + size_; }

private:
    std::array<Move, CAPACITY> moves_;  // left uninitialised: only the first size_ are set
    int size_ = 0;
};

void generate_pseudo_legal(const Position& pos, MoveList& moves);
// Captures and promotions only, for quiescence search.
void generate_pseudo_legal_captures(const Position& pos, MoveList& moves);

std::vector<Move> generate_legal(Position& pos);

// Resolve a UCI move string against the legal moves; throws FenError
// if there is no such move.
Move move_from_uci(Position& pos, const std::string& text);

}  // namespace ce
