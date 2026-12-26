/**
 * @file common.cpp
 * @brief Mate distances, the waitable event and repetition detection.
 */

#include "search/common.hpp"

#include <algorithm>
#include <cstdlib>

namespace ce
{

int mate_distance_in_moves(int score)
{
    const int plies = MATE - std::abs(score);
    const int moves = (plies + 1) / 2;
    return score > 0 ? moves : -moves;
}

void Event::set()
{
    {
        std::lock_guard lock(mutex_);
        flag_.store(true, std::memory_order_release);
    }
    cv_.notify_all();
}

void Event::clear()
{
    std::lock_guard lock(mutex_);
    flag_.store(false, std::memory_order_release);
}

void Event::wait()
{
    std::unique_lock lock(mutex_);
    cv_.wait(lock, [this] { return flag_.load(std::memory_order_acquire); });
}

bool is_repetition(const Position& pos)
{
    const auto& history = pos.history();
    const std::int64_t length = static_cast<std::int64_t>(history.size());
    const std::int64_t oldest = std::max<std::int64_t>(0, length - pos.halfmove_clock());
    for (std::int64_t index = length - 2; index >= oldest; index -= 2)
    {
        if (history[static_cast<std::size_t>(index)].key == pos.key())
        {
            return true;
        }
    }
    return false;
}

}  // namespace ce
