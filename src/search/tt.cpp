/**
 * @file tt.cpp
 * @brief Packing, replacement and mate score adjustment of table entries.
 */

#include "search/tt.hpp"

#include <algorithm>
#include <bit>
#include <cassert>

#include "search/common.hpp"

namespace ce
{

namespace
{

constexpr std::uint64_t MOVE_MASK = 0xFFFF;
constexpr std::uint64_t SCORE_MASK = 0xFFFF;
constexpr std::uint64_t BOUND_MASK = 0x3;
constexpr std::uint64_t DEPTH_MASK = 0xFF;
constexpr int SCORE_SHIFT = 16;
constexpr int SCORE_OFFSET = 1 << 15;
constexpr int BOUND_SHIFT = 32;
constexpr int DEPTH_SHIFT = 34;
constexpr int GENERATION_SHIFT = 42;
constexpr std::uint64_t VALID = std::uint64_t{1} << 63;

// Mate scores are stored relative to the node, not the root.
int to_tt_score(int score, int ply)
{
    if (score >= MATE_IN_MAX_PLY)
    {
        return score + ply;
    }
    if (score <= -MATE_IN_MAX_PLY)
    {
        return score - ply;
    }
    return score;
}

int from_tt_score(int score, int ply)
{
    if (score >= MATE_IN_MAX_PLY)
    {
        return score - ply;
    }
    if (score <= -MATE_IN_MAX_PLY)
    {
        return score + ply;
    }
    return score;
}

int depth_of(std::uint64_t data) { return static_cast<int>((data >> DEPTH_SHIFT) & DEPTH_MASK); }

}  // namespace

void TranspositionTable::resize(int megabytes)
{
    const std::uint64_t bytes = static_cast<std::uint64_t>(megabytes) * 1024 * 1024;
    const std::uint64_t count = std::max<std::uint64_t>(1024, bytes / sizeof(Entry));
    const std::uint64_t size = std::bit_floor(count);
    mask_ = size - 1;
    entries_.clear();
    entries_.shrink_to_fit();
    entries_.resize(size);
    entries_used_ = 0;
    generation_ = 0;
}

void TranspositionTable::clear()
{
    std::fill(entries_.begin(), entries_.end(), Entry{});
    generation_ = 0;
    entries_used_ = 0;
}

std::optional<TTProbe> TranspositionTable::probe(Key key, int ply) const
{
    const Entry& entry = entries_[key & mask_];
    if (!entry.data || entry.key != key)
    {
        return std::nullopt;
    }
    const int score = static_cast<int>((entry.data >> SCORE_SHIFT) & SCORE_MASK) - SCORE_OFFSET;
    return TTProbe{depth_of(entry.data), from_tt_score(score, ply),
                   static_cast<Bound>((entry.data >> BOUND_SHIFT) & BOUND_MASK),
                   static_cast<Move>(entry.data & MOVE_MASK)};
}

void TranspositionTable::store(Key key, int ply, int depth, int score, Bound bound, Move move)
{
    const int stored_score = to_tt_score(score, ply);
    assert(depth >= 0 && depth <= static_cast<int>(DEPTH_MASK));
    assert(stored_score >= -SCORE_OFFSET && stored_score < SCORE_OFFSET);
    Entry& entry = entries_[key & mask_];
    const std::uint64_t existing = entry.data;

    if (!existing)
    {
        ++entries_used_;
    }
    else if (entry.key == key)
    {
        // A move is worth keeping even when the new search found none.
        if (move == MOVE_NONE)
        {
            move = static_cast<Move>(existing & MOVE_MASK);
        }
        if (depth < depth_of(existing) && bound != TT_EXACT)
        {
            return;
        }
    }
    else if (((existing >> GENERATION_SHIFT) & GENERATION_MASK) == generation_ &&
             depth_of(existing) > depth)
    {
        return;  // a deeper entry from this same search is worth more than this one
    }

    entry.key = key;
    entry.data = VALID | (static_cast<std::uint64_t>(generation_) << GENERATION_SHIFT) |
                 (static_cast<std::uint64_t>(depth) << DEPTH_SHIFT) |
                 (static_cast<std::uint64_t>(bound) << BOUND_SHIFT) |
                 (static_cast<std::uint64_t>(stored_score + SCORE_OFFSET) << SCORE_SHIFT) | move;
}

int TranspositionTable::hashfull() const
{
    return static_cast<int>(std::min<std::uint64_t>(1000, entries_used_ * 1000 / entries_.size()));
}

}  // namespace ce
