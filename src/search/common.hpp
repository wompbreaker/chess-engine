/**
 * @file common.hpp
 * @brief Shared search types and helpers.
 */
#pragma once

#include <atomic>
#include <condition_variable>
#include <cstdint>
#include <functional>
#include <memory>
#include <mutex>
#include <vector>

#include "position.hpp"

namespace ce
{

inline constexpr int INF = 32000;
inline constexpr int MATE = 31000;
inline constexpr int MAX_PLY = 128;
inline constexpr int MATE_IN_MAX_PLY = MATE - MAX_PLY;
inline constexpr int DRAW = 0;

inline bool is_mate_score(int score)
{
    return score >= MATE_IN_MAX_PLY || score <= -MATE_IN_MAX_PLY;
}

// Signed mate distance in moves, as UCI's `score mate` expects.
int mate_distance_in_moves(int score);

struct SearchResult
{
    Move best_move = MOVE_NONE;
    int score = 0;
    int depth = 0;
    int seldepth = 0;
    std::uint64_t nodes = 0;
    double time = 0.0;
    std::vector<Move> pv;
};

// A thread-safe flag that can also be waited on.
class Event
{
public:
    void set();
    void clear();
    bool is_set() const { return flag_.load(std::memory_order_acquire); }
    void wait();

private:
    std::atomic<bool> flag_{false};
    std::mutex mutex_;
    std::condition_variable cv_;
};

// Per-search signals, created by the caller before the search starts so a `stop` or
// `ponderhit` sent before it begins is never lost.
struct SearchSignals
{
    std::shared_ptr<Event> stop = std::make_shared<Event>();
    std::shared_ptr<Event> ponderhit = std::make_shared<Event>();
};

// Thrown when a limit is hit, to unwind out of the recursion.
struct SearchAborted
{
};

using IterationCallback = std::function<void(const SearchResult&)>;

// A single repetition counts as a draw inside the search.
bool is_repetition(const Position& pos);

}  // namespace ce
