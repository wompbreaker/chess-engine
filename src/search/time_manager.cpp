/**
 * @file time_manager.cpp
 * @brief Parsing of `go` arguments and the time budget of a search.
 */

#include "search/time_manager.hpp"

#include <algorithm>
#include <limits>
#include <set>
#include <utility>

#include "text.hpp"

namespace ce
{

namespace
{

constexpr double INF_TIME = std::numeric_limits<double>::infinity();
constexpr double MS_PER_SECOND = 1000;

// How a clock is spent. The shares are of the time left, after the move overhead.
constexpr std::int64_t DEFAULT_MOVES_LEFT = 30;  // assumed when the GUI does not say
constexpr double INCREMENT_SHARE = 0.75;         // of each increment
constexpr double MAX_SOFT_SHARE = 0.2;
constexpr double MAX_HARD_SHARE = 0.5;
constexpr double HARD_TO_SOFT_RATIO = 4;
// Starting a new iteration past this share of the soft limit usually means aborting it part-way.
constexpr double LATEST_START_SHARE = 0.5;

const std::set<std::string> KEYWORDS = {"searchmoves", "ponder", "wtime",     "btime",
                                        "winc",        "binc",   "movestogo", "depth",
                                        "nodes",       "mate",   "movetime",  "infinite"};

// `max(1, time - overhead)`. Move Overhead is never negative (see setoption), so this cannot
// overflow even when the overhead saturated to int64.
std::int64_t after_overhead(std::int64_t time, std::int64_t overhead)
{
    return time > overhead ? time - overhead : 1;
}

}  // namespace

SearchLimits SearchLimits::parse(const std::vector<std::string>& tokens, std::int64_t move_overhead)
{
    SearchLimits limits;
    limits.move_overhead = move_overhead;
    std::size_t index = 0;
    while (index < tokens.size())
    {
        const std::string& token = tokens[index];
        if (token == "infinite")
        {
            limits.infinite = true;
        }
        else if (token == "ponder")
        {
            limits.ponder = true;
        }
        else if (token == "searchmoves")
        {
            ++index;
            while (index < tokens.size() && !KEYWORDS.contains(tokens[index]))
            {
                limits.searchmoves_uci.push_back(tokens[index]);
                ++index;
            }
            continue;
        }
        else if (index + 1 < tokens.size())
        {
            const auto number = text::parse_int(tokens[index + 1]);
            if (!number)
            {
                ++index;
                continue;
            }
            if (token == "depth")
            {
                limits.depth = number;
            }
            else if (token == "nodes")
            {
                limits.nodes = number;
            }
            else if (token == "movetime")
            {
                limits.movetime = number;
            }
            else if (token == "wtime")
            {
                limits.wtime = number;
            }
            else if (token == "btime")
            {
                limits.btime = number;
            }
            else if (token == "winc")
            {
                limits.winc = *number;
            }
            else if (token == "binc")
            {
                limits.binc = *number;
            }
            else if (token == "movestogo")
            {
                limits.movestogo = number;
            }
            ++index;
        }
        ++index;
    }
    return limits;
}

TimeManager::TimeManager(const SearchLimits& limits, Color side_to_move,
                         std::shared_ptr<Event> ponderhit)
    : limits_(limits),
      side_to_move_(side_to_move),
      ponderhit_(std::move(ponderhit)),
      start_(std::chrono::steady_clock::now())
{
    if (limits_.ponder)
    {
        // Pondering is on the opponent's clock, so think until told otherwise.
        soft_limit_ = hard_limit_ = INF_TIME;
    }
    else
    {
        set_budget();
    }
    const std::int64_t depth = limits_.depth.value_or(0);
    max_depth_ = std::min<std::int64_t>(depth ? depth : MAX_DEPTH, MAX_DEPTH);
}

void TimeManager::set_budget()
{
    const SearchLimits& l = limits_;
    if (l.infinite || (l.depth && !l.movetime))
    {
        soft_limit_ = hard_limit_ = INF_TIME;
        return;
    }
    if (l.movetime)
    {
        const double budget =
            static_cast<double>(after_overhead(*l.movetime, l.move_overhead)) / MS_PER_SECOND;
        soft_limit_ = hard_limit_ = budget;
        return;
    }
    const auto remaining = side_to_move_ == WHITE ? l.wtime : l.btime;
    if (!remaining)
    {
        if (l.nodes)
        {
            soft_limit_ = hard_limit_ = INF_TIME;
        }
        else
        {
            soft_limit_ = hard_limit_ = 1.0;  // no clock information at all
        }
        return;
    }
    const std::int64_t increment = side_to_move_ == WHITE ? l.winc : l.binc;
    const std::int64_t moves_left = l.movestogo.value_or(0) ? *l.movestogo : DEFAULT_MOVES_LEFT;
    const double usable = static_cast<double>(after_overhead(*remaining, l.move_overhead));
    double target =
        usable / static_cast<double>(moves_left) + static_cast<double>(increment) * INCREMENT_SHARE;
    target = std::min(target, usable * MAX_SOFT_SHARE);
    const double hard = std::min(usable * MAX_HARD_SHARE, target * HARD_TO_SOFT_RATIO);
    soft_limit_ = std::max(target, 1.0) / MS_PER_SECOND;
    hard_limit_ = std::max(hard, 1.0) / MS_PER_SECOND;
}

double TimeManager::elapsed() const
{
    return std::chrono::duration<double>(std::chrono::steady_clock::now() - start_).count();
}

void TimeManager::poll_ponderhit()
{
    if (limits_.ponder && ponderhit_ && ponderhit_->is_set())
    {
        // Time already spent pondering counts against the budget.
        limits_.ponder = false;
        set_budget();
    }
}

bool TimeManager::should_start_iteration(int depth)
{
    if (depth > max_depth_)
    {
        return false;
    }
    poll_ponderhit();
    // Time saved on a clock helps later moves, but what is left of a movetime is lost.
    const double latest_start = limits_.movetime ? soft_limit_ : soft_limit_ * LATEST_START_SHARE;
    return elapsed() < latest_start;
}

bool TimeManager::has_deadline()
{
    poll_ponderhit();
    return soft_limit_ != INF_TIME;
}

bool TimeManager::should_stop()
{
    poll_ponderhit();
    return elapsed() >= hard_limit_;
}

}  // namespace ce
