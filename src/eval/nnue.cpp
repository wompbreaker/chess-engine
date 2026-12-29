/**
 * @file nnue.cpp
 * @brief Neural network evaluation with incrementally updated accumulators.
 */

#include "eval/nnue.hpp"

#include <algorithm>
#include <cassert>
#include <cstdint>
#include <utility>

#include "eval/classical.hpp"
#include "search/common.hpp"

namespace ce
{

using nnue::Accumulator;

NnueEvaluator::NnueEvaluator(std::shared_ptr<const nnue::Network> network)
    : network_(std::move(network)), stack_(MAX_PLY + 1)
{
    reset(Position());
}

const Accumulator& NnueEvaluator::weights(Color view, const PlacedPiece& placed) const
{
    // Each side sees its own pieces first and moving up the board.
    const bool is_enemy = color_of(placed.piece) != view;
    const Square square = view == WHITE ? placed.square : flip_rank(placed.square);
    const Piece piece = make_piece(is_enemy ? BLACK : WHITE, type_of(placed.piece));
    return network_->feature_weights[piece * SQUARE_NB + square];
}

void NnueEvaluator::reset(const Position& pos)
{
    top_ = 0;
    Entry& entry = stack_[0];
    entry.views.fill(network_->feature_biases);
    for (Bitboard pieces = pos.occupied_all(); pieces; pieces &= pieces - 1)
    {
        const Square square = lsb(pieces);
        const PlacedPiece placed{pos.piece_on(square), square};
        for (const Color view : {WHITE, BLACK})
        {
            const Accumulator& added = weights(view, placed);
            for (std::size_t i = 0; i < added.size(); ++i)
            {
                entry.views[view][i] = static_cast<std::int16_t>(entry.views[view][i] + added[i]);
            }
        }
    }
    entry.computed = true;
}

void NnueEvaluator::on_make(const Position& pos, Move move)
{
    assert(top_ + 1 < stack_.size());
    Entry& entry = stack_[++top_];
    entry.added_count = 0;
    entry.removed_count = 0;
    entry.computed = false;

    // The move is already on the board.
    const Color us = pos.side_to_move() ^ 1;
    const Square target = move_target(move);
    const MoveFlags flags = move_flags(move);
    const Piece placed = pos.piece_on(target);
    entry.add(placed, target);
    entry.remove(flags & PROMOTION_BIT ? make_piece(us, PAWN) : placed, move_origin(move));

    if (flags == KING_CASTLE)
    {
        entry.add(make_piece(us, ROOK), target - 1);
        entry.remove(make_piece(us, ROOK), target + 1);
    }
    else if (flags == QUEEN_CASTLE)
    {
        entry.add(make_piece(us, ROOK), target + 1);
        entry.remove(make_piece(us, ROOK), target - 2);
    }
    else if (flags & CAPTURE_BIT)
    {
        entry.remove(pos.history().back().captured,
                     flags == EP_CAPTURE ? target - pawn_push(us) : target);
    }
}

void NnueEvaluator::on_unmake(const Position&, Move)
{
    assert(top_ > 0);
    --top_;
}

void NnueEvaluator::compute(const Entry& previous, Entry& entry) const
{
    for (const Color view : {WHITE, BLACK})
    {
        const Accumulator& before = previous.views[view];
        Accumulator& after = entry.views[view];
        const Accumulator& added = weights(view, entry.added[0]);
        const Accumulator& removed = weights(view, entry.removed[0]);
        // One loop for each kind of move, so that the compiler can vectorise them.
        if (entry.removed_count == 1)
        {
            for (std::size_t i = 0; i < after.size(); ++i)
            {
                after[i] = static_cast<std::int16_t>(before[i] + added[i] - removed[i]);
            }
            continue;
        }
        const Accumulator& removed_too = weights(view, entry.removed[1]);
        if (entry.added_count == 1)
        {
            for (std::size_t i = 0; i < after.size(); ++i)
            {
                after[i] =
                    static_cast<std::int16_t>(before[i] + added[i] - removed[i] - removed_too[i]);
            }
            continue;
        }
        const Accumulator& added_too = weights(view, entry.added[1]);
        for (std::size_t i = 0; i < after.size(); ++i)
        {
            after[i] = static_cast<std::int16_t>(before[i] + added[i] - removed[i] + added_too[i] -
                                                 removed_too[i]);
        }
    }
    entry.computed = true;
}

const std::array<Accumulator, COLOR_NB>& NnueEvaluator::accumulators()
{
    std::size_t computed = top_;
    while (!stack_[computed].computed)
    {
        --computed;
    }
    for (; computed < top_; ++computed)
    {
        compute(stack_[computed], stack_[computed + 1]);
    }
    return stack_[top_].views;
}

int NnueEvaluator::evaluate(const Position& pos)
{
    if (is_insufficient_material(pos))
    {
        return 0;
    }
    const auto& views = accumulators();
    const Color us = pos.side_to_move();
    const int score = nnue::output(*network_, views[us], views[us ^ 1]);
    return std::clamp(score, -MAX_EVALUATION, MAX_EVALUATION);
}

}  // namespace ce
