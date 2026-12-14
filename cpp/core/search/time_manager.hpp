// UCI search limits and soft/hard time budgets, mirroring search/time_manager.py.
// The budget formulas are identical from v5 to v8.1.
#pragma once

#include <chrono>
#include <cstdint>
#include <optional>
#include <string>
#include <vector>

#include "core/search/common.hpp"

namespace ce {

inline constexpr int MAX_DEPTH = 64;

struct SearchLimits {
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

    // ``supports_ponder``: v7+ parse `ponder` and `searchmoves`; before that `ponder`
    // simply meant an infinite search and `searchmoves` was not understood.
    static SearchLimits parse(const std::vector<std::string>& tokens, std::int64_t move_overhead,
                              bool supports_ponder);
};

class TimeManager {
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
