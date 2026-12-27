/**
 * @file score.hpp
 * @brief A packed (midgame, endgame) score.
 */
#pragma once

#include <cstdint>

namespace ce
{

// A (midgame, endgame) pair in centipawns, interpolated by game phase at the end. Both halves
// share one integer, so a single addition updates the two.
class Score
{
public:
    constexpr Score() = default;
    constexpr Score(int midgame, int endgame)
        : packed_(static_cast<std::int64_t>(endgame) * ENDGAME_UNIT + midgame)
    {
    }

    constexpr int mg() const { return static_cast<std::int32_t>(packed_); }
    // A negative midgame half borrows from the endgame half; the rounding gives it back.
    constexpr int eg() const
    {
        return static_cast<std::int32_t>((packed_ + ENDGAME_UNIT / 2) >> ENDGAME_SHIFT);
    }

    constexpr Score& operator+=(Score other)
    {
        packed_ += other.packed_;
        return *this;
    }
    constexpr Score& operator-=(Score other)
    {
        packed_ -= other.packed_;
        return *this;
    }
    friend constexpr Score operator+(Score a, Score b) { return a += b; }
    friend constexpr Score operator-(Score a, Score b) { return a -= b; }
    friend constexpr bool operator==(Score, Score) = default;

private:
    // The endgame half sits above the 32 bits of the midgame half.
    static constexpr int ENDGAME_SHIFT = 32;
    static constexpr std::int64_t ENDGAME_UNIT = std::int64_t{1} << ENDGAME_SHIFT;

    std::int64_t packed_ = 0;
};

}  // namespace ce
