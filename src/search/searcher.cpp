/**
 * @file searcher.cpp
 * @brief The search: iterative deepening, negamax and quiescence.
 */

#include "search/searcher.hpp"

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <span>
#include <utility>

#include "eval/classical.hpp"

namespace ce
{

namespace
{

// Midgame values for capture ordering and delta pruning, with the king worth nothing.
constexpr int VALUE[PIECE_TYPE_NB] = {100, 320, 335, 500, 960, 0};
constexpr int DELTA_MARGIN = 200;

// The depth of quiescence results in the transposition table, below every depth of the main search.
constexpr int QUIESCENCE_DEPTH = 0;

// Pruning on the static evaluation: how far from the leaves, the margin above beta for each ply
// left, and the margin below alpha at any depth.
constexpr int EVALUATION_PRUNING_DEPTH = 6;
constexpr int REVERSE_FUTILITY_MARGIN = 80;
constexpr int FUTILITY_MARGIN = 100;

// Late move pruning: how far from the leaves. With one ply left, too many late moves still matter.
constexpr int LATE_MOVE_PRUNING_MIN_DEPTH = 2;
constexpr int LATE_MOVE_PRUNING_MAX_DEPTH = 6;
constexpr int LATE_MOVE_BASE = 8;

// Marks a position in check, which has no static evaluation.
constexpr int NO_EVALUATION = INF;

// Aspiration windows: the first depth, the distance from the previous score to each bound, and the
// distance from which a bound is dropped instead of moved.
constexpr int ASPIRATION_MIN_DEPTH = 5;
constexpr int ASPIRATION_MARGIN = 20;
constexpr int ASPIRATION_MARGIN_MAX = 800;

constexpr std::uint64_t NODES_PER_CLOCK_CHECK = 2048;
constexpr int FIFTY_MOVES = 100;  // in plies

// Null-move pruning reduces by the base, plus one for every NULL_MOVE_DEPTH_STEP of depth.
constexpr int NULL_MOVE_MIN_DEPTH = 3;
constexpr int NULL_MOVE_BASE = 2;
constexpr int NULL_MOVE_DEPTH_STEP = 6;

// Late move reductions start at this depth, after this many quiet moves.
constexpr int LMR_MIN_DEPTH = 3;
constexpr int LMR_MIN_QUIETS = 3;
constexpr double LMR_BASE = 0.75;
constexpr double LMR_DIVISOR = 2.25;
constexpr int LMR_TABLE_SIZE = 64;
// This much history score changes the reduction by one ply, up to the limit.
constexpr int LMR_HISTORY_STEP = 4096;
constexpr int LMR_HISTORY_MAX = 2;

bool is_quiet(Move move) { return !(move_flags(move) & (CAPTURE_BIT | PROMOTION_BIT)); }

// Late move reductions by [depth][quiet moves already tried]. The last entry serves all above it.
const auto REDUCTION = []
{
    std::array<std::array<std::uint8_t, LMR_TABLE_SIZE>, LMR_TABLE_SIZE> table{};
    for (int depth = 1; depth < LMR_TABLE_SIZE; ++depth)
    {
        for (int tried = 1; tried < LMR_TABLE_SIZE; ++tried)
        {
            table[depth][tried] = static_cast<std::uint8_t>(
                LMR_BASE + std::log(depth) * std::log(tried) / LMR_DIVISOR);
        }
    }
    return table;
}();

int late_move_reduction(int depth, int quiets_tried, bool is_pv, int history)
{
    constexpr int last = LMR_TABLE_SIZE - 1;
    int reduction = REDUCTION[std::min(depth, last)][std::min(quiets_tried, last)];
    if (is_pv)
    {
        reduction -= 1;
    }
    // Moves that have done well before are reduced less, and those that have done badly more.
    reduction -= std::clamp(history / LMR_HISTORY_STEP, -LMR_HISTORY_MAX, LMR_HISTORY_MAX);
    return std::max(0, std::min(reduction, depth - 2));
}

// How many quiet moves to try before the rest are skipped. Late moves succeed more often when the
// position is improving, so it gets twice as many.
int late_move_limit(int depth, bool improving)
{
    const int limit = LATE_MOVE_BASE + depth * depth;
    return improving ? limit : limit / 2;
}

// Whether a stored result already answers a search of this depth and window.
bool is_tt_cutoff(const TTProbe& entry, int depth, int alpha, int beta)
{
    if (entry.depth < depth)
    {
        return false;
    }
    return entry.bound == TT_EXACT || (entry.bound == TT_LOWER && entry.score >= beta) ||
           (entry.bound == TT_UPPER && entry.score <= alpha);
}

Bound bound_of(int score, int alpha, int beta)
{
    if (score >= beta)
    {
        return TT_LOWER;
    }
    return score > alpha ? TT_EXACT : TT_UPPER;
}

// Whether a capture can still matter to quiescence search, where `best` is the score so far.
bool is_worth_searching(const Position& pos, Move move, int best, int alpha)
{
    const int gain = move_flags(move) == EP_CAPTURE
                         ? VALUE[PAWN]
                         : VALUE[type_of(pos.piece_on(move_target(move)))];
    // Delta pruning: even winning this material would not reach alpha.
    if (best + gain + DELTA_MARGIN < alpha)
    {
        return false;
    }
    // Captures that lose material on the exchange only make quiescence explode.
    const int attacker = VALUE[type_of(pos.piece_on(move_origin(move)))];
    return gain >= attacker || see(pos, move) >= 0;
}

}  // namespace

void Searcher::check_limits()
{
    // The node limit is a cheap compare, so it is exact. The clock is checked rarely.
    if (max_nodes_ && static_cast<std::int64_t>(nodes_) >= *max_nodes_)
    {
        throw SearchAborted{};
    }
    if (nodes_ % NODES_PER_CLOCK_CHECK != 0)
    {
        return;
    }
    if (stop_->is_set())
    {
        throw SearchAborted{};
    }
    if (time_->should_stop())
    {
        throw SearchAborted{};
    }
}

void Searcher::unwind_to(Position& pos, std::size_t root_ply)
{
    while (pos.history().size() > root_ply)
    {
        const Move move = pos.history().back().move;
        if (move == MOVE_NONE)
        {
            pos.unmake_null_move();
        }
        else
        {
            unmake(pos, move);
        }
    }
}

bool Searcher::is_draw(Position& pos) const
{
    if (pos.halfmove_clock() >= FIFTY_MOVES)
    {
        // Checkmate on the last move still wins; the search finds it when this returns false.
        const bool mated = pos.in_check() && generate_legal(pos).empty();
        return !mated;
    }
    if (is_insufficient_material(pos))
    {
        return true;
    }
    return is_repetition(pos);
}

void Searcher::update_pv(int ply, Move move)
{
    auto& row = pv_[ply];
    row[0] = move;
    const int length = std::min(pv_length_[ply + 1], MAX_PLY - 1);
    const auto& child = pv_[ply + 1];
    for (int index = 0; index < length; ++index)
    {
        row[index + 1] = child[index];
    }
    pv_length_[ply] = length + 1;
}

std::vector<Move> Searcher::collect_pv() const
{
    return {pv_[0].begin(), pv_[0].begin() + pv_length_[0]};
}

std::vector<Move> Searcher::legal_root_moves(Position& pos, const SearchLimits& limits)
{
    std::vector<Move> moves = generate_legal(pos);
    if (!limits.searchmoves.empty())
    {
        std::vector<Move> allowed;
        for (const Move move : moves)
        {
            if (std::find(limits.searchmoves.begin(), limits.searchmoves.end(), move) !=
                limits.searchmoves.end())
            {
                allowed.push_back(move);
            }
        }
        if (!allowed.empty())
        {
            moves = std::move(allowed);
        }
    }
    return moves;
}

SearchResult Searcher::search(Position& pos, const SearchLimits& limits,
                              const IterationCallback& on_iteration, const SearchSignals& signals)
{
    stop_ = signals.stop;
    nodes_ = 0;
    max_nodes_ = limits.nodes;
    time_ = std::make_unique<TimeManager>(limits, pos.side_to_move(), signals.ponderhit);
    tt_.new_search();
    evaluator_.reset(pos);
    const std::size_t root_ply = pos.history().size();

    SearchResult result;
    root_moves_ = legal_root_moves(pos, limits);
    if (root_moves_.empty())
    {
        result.score = pos.in_check() ? -MATE : DRAW;
        return result;
    }
    result.best_move = root_moves_[0];

    for (int depth = 1; depth < MAX_PLY; ++depth)
    {
        if (stop_->is_set() || !time_->should_start_iteration(depth))
        {
            break;
        }
        seldepth_ = 0;
        int score;
        try
        {
            score = search_root(pos, depth, result.score);
        }
        catch (const SearchAborted&)
        {
            unwind_to(pos, root_ply);
            break;
        }
        auto pv = collect_pv();
        if (!pv.empty())
        {
            result.best_move = pv[0];
            result.pv = pv;
        }
        result.score = score;
        result.depth = depth;
        result.seldepth = seldepth_;
        result.nodes = nodes_;
        result.time = time_->elapsed();
        if (on_iteration)
        {
            on_iteration(result);
        }

        // A forced mate is already proven; searching deeper cannot improve on it.
        if (is_mate_score(score) && depth >= MATE - std::abs(score))
        {
            break;
        }
        // One legal move: depth 1 gives a score and a ponder move; save the clock.
        if (root_moves_.size() == 1 && time_->has_deadline())
        {
            break;
        }
    }
    result.nodes = nodes_;
    result.time = time_->elapsed();
    return result;
}

int Searcher::search_root(Position& pos, int depth, int previous)
{
    // Shallow scores still jump around, and a mate score is no guide to the next one.
    if (depth < ASPIRATION_MIN_DEPTH || is_mate_score(previous))
    {
        return negamax(pos, depth, -INF, INF, 0);
    }
    int margin = ASPIRATION_MARGIN;
    int alpha = previous - margin;
    int beta = previous + margin;
    while (true)
    {
        const int score = negamax(pos, depth, alpha, beta, 0);
        if (alpha < score && score < beta)
        {
            return score;
        }
        // Outside the window the score is only a bound, so widen that side and search again.
        margin *= 2;
        const bool unlimited = margin > ASPIRATION_MARGIN_MAX || is_mate_score(score);
        if (score <= alpha)
        {
            alpha = unlimited ? -INF : score - margin;
        }
        else
        {
            beta = unlimited ? INF : score + margin;
        }
    }
}

bool Searcher::can_use_null_move(const Position& pos, int depth, int beta, int ply, bool is_pv,
                                 bool in_check) const
{
    // Passing is unsound in zugzwang, so a side with only pawns and king never passes.
    if (is_pv || in_check || depth < NULL_MOVE_MIN_DEPTH || ply == 0)
    {
        return false;
    }
    if (is_mate_score(beta))
    {
        return false;
    }
    // Two passes repeat the position, so the opponent could refute any pass with a draw.
    if (pos.history().back().move == MOVE_NONE)
    {
        return false;
    }
    const Color us = pos.side_to_move();
    return (pos.pieces(us, KNIGHT) | pos.pieces(us, BISHOP) | pos.pieces(us, ROOK) |
            pos.pieces(us, QUEEN)) != 0;
}

bool Searcher::can_prune_on_evaluation(int depth, int beta, bool is_pv, bool in_check)
{
    // In check the static evaluation says little, and against a mate score it says nothing.
    return !is_pv && !in_check && depth <= EVALUATION_PRUNING_DEPTH && !is_mate_score(beta);
}

bool Searcher::is_improving(int ply) const
{
    // Without two evaluations to compare, assume the case that prunes less.
    if (ply < 2 || evaluations_[ply] == NO_EVALUATION || evaluations_[ply - 2] == NO_EVALUATION)
    {
        return true;
    }
    return evaluations_[ply] > evaluations_[ply - 2];
}

int Searcher::null_move_score(Position& pos, int depth, int beta, int ply)
{
    const int reduction = NULL_MOVE_BASE + depth / NULL_MOVE_DEPTH_STEP;
    pos.make_null_move();
    const int score = -negamax(pos, depth - 1 - reduction, -beta, -beta + 1, ply + 1);
    pos.unmake_null_move();
    return score;
}

void Searcher::sort_root_moves(const Position& pos, Move tt_move)
{
    MovePicker sorted(pos, ordering_, root_moves_, 0, tt_move);
    for (Move& move : root_moves_)
    {
        move = sorted.next();
    }
}

int Searcher::negamax(Position& pos, int depth, int alpha, int beta, int ply)
{
    pv_length_[ply] = 0;
    const bool is_pv = beta - alpha > 1;

    if (ply > 0)
    {
        if (is_draw(pos))
        {
            return DRAW;
        }
        // Mate distance pruning.
        alpha = std::max(alpha, -MATE + ply);
        beta = std::min(beta, MATE - ply - 1);
        if (alpha >= beta)
        {
            return alpha;
        }
    }

    // Check extension: with no depth left, a side in check still gets a full look at its evasions.
    if (depth <= 0 && pos.in_check())
    {
        depth = 1;
    }
    if (depth <= 0 || ply >= MAX_PLY - 1)
    {
        return quiescence(pos, alpha, beta, ply);
    }

    check_limits();
    ++nodes_;

    Move tt_move = MOVE_NONE;
    if (const auto entry = tt_.probe(pos.key(), ply))
    {
        tt_move = entry->move;
        // A PV node needs an exact value, or the PV itself becomes unreliable.
        if (!is_pv && ply > 0 && is_tt_cutoff(*entry, depth, alpha, beta))
        {
            return entry->score;
        }
    }

    const bool in_check = pos.in_check();
    const int evaluation = in_check ? NO_EVALUATION : evaluator_.evaluate(pos);
    evaluations_[ply] = evaluation;

    // The most a quiet move is expected to reach, when that is too little to raise alpha.
    std::optional<int> futility_score;
    if (can_prune_on_evaluation(depth, beta, is_pv, in_check))
    {
        // Reverse futility pruning: this far above beta, the lead should survive the plies left.
        const int score = evaluation - REVERSE_FUTILITY_MARGIN * depth;
        if (score >= beta)
        {
            return score;
        }
        if (evaluation + FUTILITY_MARGIN <= alpha)
        {
            futility_score = evaluation + FUTILITY_MARGIN;
        }
    }

    if (can_use_null_move(pos, depth, beta, ply, is_pv, in_check))
    {
        const int score = null_move_score(pos, depth, beta, ply);
        if (score >= beta)
        {
            return is_mate_score(score) ? beta : score;
        }
    }

    ordering_.clear_killers(ply + 2);
    MoveList generated;
    std::span<const Move> moves;
    if (ply == 0)
    {
        sort_root_moves(pos, tt_move);
        moves = root_moves_;
    }
    else
    {
        generate_pseudo_legal(pos, generated);
        moves = generated;
    }
    MovePicker picker(pos, ordering_, moves, ply, tt_move);

    int best = -INF;
    Move best_move = MOVE_NONE;
    int legal = 0;
    MoveList failed_quiets;
    const auto continuations = OrderingTables::continuations(pos);
    const bool prune_late_moves = !is_pv && !in_check && depth >= LATE_MOVE_PRUNING_MIN_DEPTH &&
                                  depth <= LATE_MOVE_PRUNING_MAX_DEPTH;
    const int late_after = late_move_limit(depth, is_improving(ply));
    const int original_alpha = alpha;

    for (Move move = picker.next(); move != MOVE_NONE; move = picker.next())
    {
        const bool quiet = is_quiet(move);
        int reduction = 0;
        if (quiet && depth >= LMR_MIN_DEPTH && !in_check && failed_quiets.size() >= LMR_MIN_QUIETS)
        {
            reduction = late_move_reduction(depth, failed_quiets.size(), is_pv,
                                            ordering_.history(pos, move, continuations));
        }
        make(pos, move);
        if (pos.left_king_in_check())
        {
            unmake(pos, move);
            continue;
        }
        ++legal;

        // Futility pruning skips quiet moves that cannot make up the gap to alpha. Late move
        // pruning skips those that come after enough others, which the ordering ranks as worse.
        // Checks are searched, and so is everything until one move is known not to lose to a
        // forced mate.
        const bool is_late = prune_late_moves && failed_quiets.size() >= late_after;
        if ((futility_score || is_late) && quiet && legal > 1 && !is_mate_score(best) &&
            !pos.in_check())
        {
            unmake(pos, move);
            best = std::max(best, futility_score.value_or(best));
            continue;
        }

        int score;
        if (legal == 1)
        {
            score = -negamax(pos, depth - 1, -beta, -alpha, ply + 1);
        }
        else
        {
            // Null window first: most moves only need to be shown to be no better.
            score = -negamax(pos, depth - 1 - reduction, -alpha - 1, -alpha, ply + 1);
            if (reduction && score > alpha)
            {
                score = -negamax(pos, depth - 1, -alpha - 1, -alpha, ply + 1);
            }
            if (alpha < score && score < beta)
            {
                score = -negamax(pos, depth - 1, -beta, -alpha, ply + 1);
            }
        }

        unmake(pos, move);

        if (score > best)
        {
            best = score;
            best_move = move;
            if (score > alpha)
            {
                alpha = score;
                update_pv(ply, move);
                if (alpha >= beta)
                {
                    if (quiet)
                    {
                        ordering_.record_cutoff(pos, move, failed_quiets, depth, ply);
                    }
                    break;
                }
            }
        }
        if (quiet)
        {
            failed_quiets.push(move);
        }
    }

    if (legal == 0)
    {
        return in_check ? -MATE + ply : DRAW;
    }

    tt_.store(pos.key(), ply, depth, best, bound_of(best, original_alpha, beta), best_move);
    return best;
}

int Searcher::quiescence(Position& pos, int alpha, int beta, int ply)
{
    check_limits();
    ++nodes_;
    seldepth_ = std::max(seldepth_, ply);

    if (ply > 0 && is_draw(pos))
    {
        return DRAW;
    }
    if (ply >= MAX_PLY - 1)
    {
        return evaluator_.evaluate(pos);
    }

    const bool in_check = pos.in_check();
    const bool is_pv = beta - alpha > 1;
    const int original_alpha = alpha;

    // Standing pat would ignore a check, so in check there is no score yet.
    int best = in_check ? -INF : evaluator_.evaluate(pos);
    if (best >= beta)
    {
        return best;
    }

    // Standing pat ends many nodes, and it costs less than a look at the table, so it comes first.
    const auto entry = tt_.probe(pos.key(), ply);
    if (!is_pv && entry && is_tt_cutoff(*entry, QUIESCENCE_DEPTH, alpha, beta))
    {
        return entry->score;
    }
    alpha = std::max(alpha, best);

    MoveList moves;
    if (in_check)
    {
        // Every evasion must be searched.
        generate_pseudo_legal(pos, moves);
    }
    else
    {
        generate_pseudo_legal_captures(pos, moves);
    }
    MovePicker picker(pos, ordering_, moves, ply, entry ? entry->move : MOVE_NONE);
    // Out of check, the loop below drops losing captures itself, after a cheaper test.
    const auto next = [&] { return in_check ? picker.next() : picker.next_unchecked(); };

    Move best_move = MOVE_NONE;
    int legal = 0;
    for (Move move = next(); move != MOVE_NONE; move = next())
    {
        const bool promotes = move_flags(move) & PROMOTION_BIT;
        if (!in_check && !promotes && !is_worth_searching(pos, move, best, alpha))
        {
            continue;
        }
        make(pos, move);
        if (pos.left_king_in_check())
        {
            unmake(pos, move);
            continue;
        }
        ++legal;
        const int score = -quiescence(pos, -beta, -alpha, ply + 1);
        unmake(pos, move);

        if (score > best)
        {
            best = score;
            best_move = move;
            if (score > alpha)
            {
                alpha = score;
                if (alpha >= beta)
                {
                    break;
                }
            }
        }
    }

    if (in_check && legal == 0)
    {
        return -MATE + ply;
    }

    // A result from the main search is worth more than this one.
    if (!entry || entry->depth <= QUIESCENCE_DEPTH)
    {
        tt_.store(pos.key(), ply, QUIESCENCE_DEPTH, best, bound_of(best, original_alpha, beta),
                  best_move);
    }
    return best;
}

}  // namespace ce
