/**
 * @file time_manager.hpp
 * @brief UCI search limits and soft/hard time budgets.
 */
#pragma once

#include <chrono>
#include <cstdint>
#include <memory>
#include <optional>
#include <string>
#include <vector>

#include "search/common.hpp"

namespace ce
{

inline constexpr int MAX_DEPTH = 64;

struct SearchLimits
{
    std::optional<std::int64_t> depth;
    std::optional<std::int64_t> nodes;
    std::optional<std::int64_t> movetime;
    std::optional<std::int64_t> wtime;
    std::optional<std::int64_t> btime;
    std::int64_t winc = 0;
    std::int64_t binc = 0;
    std::optional<std::int64_t> movestogo;
    bool infinite = false;
    bool ponder = false;
    std::int64_t move_overhead = 10;
    std::vector<Move> searchmoves;
    std::vector<std::string> searchmoves_uci;

    // The arguments of a UCI `go`. Unknown tokens are skipped.
    static SearchLimits parse(const std::vector<std::string>& tokens, std::int64_t move_overhead);
};

class TimeManager
{
public:
    TimeManager(const SearchLimits& limits, Color side_to_move, std::shared_ptr<Event> ponderhit);

    double elapsed() const;
    bool should_start_iteration(int depth);
    bool should_stop();
    // Whether a clock limits this search, as opposed to depth, nodes or `stop`. Only
    // then may the search end early on its own, e.g. with a single legal move.
    bool has_deadline();

private:
    void poll_ponderhit();
    void set_budget();

    SearchLimits limits_;
    Color side_to_move_;
    std::shared_ptr<Event> ponderhit_;
    std::chrono::steady_clock::time_point start_;
    double soft_limit_ = 0;
    double hard_limit_ = 0;
    std::int64_t max_depth_ = MAX_DEPTH;
};

}  // namespace ce
