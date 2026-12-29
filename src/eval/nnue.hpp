/**
 * @file nnue.hpp
 * @brief Neural network evaluation with incrementally updated accumulators.
 *
 * `on_make` only notes which pieces changed. The accumulators are computed when a position is
 * evaluated, because the search makes many moves that it never evaluates.
 */
#pragma once

#include <array>
#include <cstddef>
#include <memory>
#include <vector>

#include "eval/evaluator.hpp"
#include "eval/nnue_network.hpp"

namespace ce
{

class NnueEvaluator final : public Evaluator
{
public:
    // Scores stay within this, well below the mate scores.
    static constexpr int MAX_EVALUATION = 20'000;

    explicit NnueEvaluator(std::shared_ptr<const nnue::Network> network);

    // `pos` must be the position of the last `reset`, with the moves passed to `on_make` since.
    // At most MAX_PLY of them can be on the stack.
    int evaluate(const Position& pos) override;
    void reset(const Position& pos) override;
    void on_make(const Position& pos, Move move) override;
    void on_unmake(const Position& pos, Move move) override;

    // The board as White and as Black see it, brought up to date first.
    const std::array<nnue::Accumulator, COLOR_NB>& accumulators();

private:
    struct PlacedPiece
    {
        Piece piece;
        Square square;
    };

    // The position after one more move, as its difference from the entry below.
    struct Entry
    {
        alignas(64) std::array<nnue::Accumulator, COLOR_NB> views;
        std::array<PlacedPiece, 2> added;
        std::array<PlacedPiece, 2> removed;
        int added_count;
        int removed_count;
        bool computed;

        void add(Piece piece, Square square) { added[added_count++] = {piece, square}; }
        void remove(Piece piece, Square square) { removed[removed_count++] = {piece, square}; }
    };

    const nnue::Accumulator& weights(Color view, const PlacedPiece& placed) const;
    void compute(const Entry& previous, Entry& entry) const;

    std::shared_ptr<const nnue::Network> network_;
    std::vector<Entry> stack_;
    std::size_t top_ = 0;
};

}  // namespace ce
