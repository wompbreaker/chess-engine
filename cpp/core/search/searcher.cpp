#include "core/search/searcher.hpp"

#include <algorithm>

#include "core/eval/classical.hpp"
#include "core/generated/tables.hpp"

namespace ce {

namespace {

// Midgame values for capture ordering and delta pruning, with the king worth nothing.
constexpr int VALUE[6] = {100, 320, 335, 500, 960, 0};
constexpr int DELTA_MARGIN = 200;

// A stable sort by descending score, as Python's ``list.sort(key=..., reverse=True)``.
// Each key is computed once, before sorting, exactly as Python does.
template <typename ScoreFn>
void sort_moves(Move* moves, int count, ScoreFn&& score_of) {
    std::array<int, 512> scores;
    for (int i = 0; i < count; ++i) scores[i] = score_of(moves[i]);
    for (int i = 1; i < count; ++i) {
        const Move move = moves[i];
        const int score = scores[i];
        int j = i - 1;
        while (j >= 0 && scores[j] < score) {
            moves[j + 1] = moves[j];
            scores[j + 1] = scores[j];
            --j;
        }
        moves[j + 1] = move;
        scores[j + 1] = score;
    }
}

bool is_quiet(Move move) { return !(move_flags(move) & (CAPTURE_BIT | PROMOTION_BIT)); }

}  // namespace

// --- Shared scaffolding ---------------------------------------------------------------------

void SearcherBase::begin(const Position& pos, const SearchLimits& limits,
                         const SearchSignals& signals) {
    stop_ = signals.stop;
    nodes_ = 0;
    max_nodes_ = limits.nodes;
    time_ = std::make_unique<TimeManager>(limits, pos.side_to_move(), signals.ponderhit);
}

void SearcherBase::check_limits() {
    // The node limit is a cheap compare, so it is exact. The clock is checked rarely.
    if (max_nodes_ && static_cast<std::int64_t>(nodes_) >= *max_nodes_) throw SearchAborted{};
    if (nodes_ & 2047) return;
    if (stop_->is_set()) throw SearchAborted{};
    if (time_->should_stop()) throw SearchAborted{};
}

void SearcherBase::unwind_to(Position& pos, std::size_t root_ply) {
    while (pos.history().size() > root_ply) {
        const Move move = pos.history().back().move;
        if (move == MOVE_NONE) {
            pos.unmake_null_move();
        } else {
            unmake(pos, move);
        }
    }
}

bool SearcherBase::is_draw(const Position& pos) const {
    if (pos.halfmove_clock() >= 100) return true;
    if (is_insufficient_material(pos)) return true;
    return is_repetition(pos);
}

void SearcherBase::update_pv(int ply, Move move) {
    auto& row = pv_[ply];
    row[0] = move;
    const int length = std::min(pv_length_[ply + 1], MAX_PLY - 1);
    const auto& child = pv_[ply + 1];
    for (int index = 0; index < length; ++index) row[index + 1] = child[index];
    pv_length_[ply] = length + 1;
}

std::vector<Move> SearcherBase::collect_pv() const {
    return {pv_[0].begin(), pv_[0].begin() + pv_length_[0]};
}

std::vector<Move> SearcherBase::legal_root_moves(Position& pos, const SearchLimits& limits,
                                                 bool notify_evaluator) {
    const Color us = pos.side_to_move();
    MoveList pseudo;
    generate_pseudo_legal(pos, pseudo);
    std::vector<Move> moves;
    for (const Move move : pseudo) {
        notify_evaluator ? make(pos, move) : pos.make_move(move);
        if (!pos.is_attacked_by(pos.king_square(us), us ^ 1)) moves.push_back(move);
        notify_evaluator ? unmake(pos, move) : pos.unmake_move();
    }
    if (!limits.searchmoves.empty()) {
        std::vector<Move> allowed;
        for (const Move move : moves) {
            if (std::find(limits.searchmoves.begin(), limits.searchmoves.end(), move) !=
                limits.searchmoves.end()) {
                allowed.push_back(move);
            }
        }
        if (!allowed.empty()) moves = std::move(allowed);
    }
    return moves;
}

// --- v5 --------------------------------------------------------------------------------------

SearchResult SearcherV5::search(Position& pos, const SearchLimits& limits,
                                const IterationCallback& on_iteration,
                                const SearchSignals& signals) {
    begin(pos, limits, signals);
    previous_pv_.clear();
    const std::size_t root_ply = pos.history().size();

    SearchResult result;
    const auto root_moves = legal_root_moves(pos, limits, false);
    if (root_moves.empty()) {
        result.score = pos.in_check() ? -MATE : DRAW;
        return result;
    }
    result.best_move = root_moves[0];

    for (int depth = 1; depth < MAX_PLY; ++depth) {
        if (stop_->is_set() || !time_->should_start_iteration(depth)) break;
        seldepth_ = 0;
        int score;
        try {
            score = negamax(pos, depth, -INF, INF, 0);
        } catch (const SearchAborted&) {
            unwind_to(pos, root_ply);
            break;
        }
        auto pv = collect_pv();
        if (!pv.empty()) {
            result.best_move = pv[0];
            result.pv = pv;
            previous_pv_ = pv;
        }
        result.score = score;
        result.depth = depth;
        result.seldepth = seldepth_;
        result.nodes = nodes_;
        result.time = time_->elapsed();
        if (on_iteration) on_iteration(result);

        // A forced mate is already proven; searching deeper cannot improve on it.
        if (is_mate_score(score) && depth >= MATE - std::abs(score)) break;
        // One legal move: depth 1 gives a score and a ponder move; save the clock.
        if (root_moves.size() == 1 && time_->has_deadline()) break;
    }
    result.nodes = nodes_;
    result.time = time_->elapsed();
    return result;
}

void SearcherV5::order(const Position& pos, MoveList& moves, int ply) const {
    constexpr int PV_BONUS = 1'000'000;
    constexpr int PROMO_BONUS = 900'000;
    constexpr int CAPTURE_BONUS = 800'000;
    const Move pv_move =
        ply < static_cast<int>(previous_pv_.size()) ? previous_pv_[ply] : MOVE_NONE;
    sort_moves(moves.begin(), moves.size, [&](Move move) {
        if (move == pv_move) return PV_BONUS;
        const int flags = move_flags(move);
        if (flags & PROMOTION_BIT) return PROMO_BONUS + VALUE[KNIGHT + (flags & 3)];
        if (flags & CAPTURE_BIT) {
            int victim = 0;
            int attacker = 0;
            if (flags != EP_CAPTURE) {
                victim = type_of(pos.piece_on(move_target(move)));
                attacker = type_of(pos.piece_on(move_origin(move)));
            }
            // Most valuable victim, least valuable attacker.
            return CAPTURE_BONUS + VALUE[victim] * 16 - VALUE[attacker];
        }
        return 0;
    });
}

int SearcherV5::negamax(Position& pos, int depth, int alpha, int beta, int ply) {
    pv_length_[ply] = 0;

    if (ply > 0) {
        if (is_draw(pos)) return DRAW;
        // Mate distance pruning.
        alpha = std::max(alpha, -MATE + ply);
        beta = std::min(beta, MATE - ply - 1);
        if (alpha >= beta) return alpha;
    }

    if (depth <= 0 || ply >= MAX_PLY - 1) return quiescence(pos, alpha, beta, ply);

    check_limits();
    ++nodes_;

    const Color us = pos.side_to_move();
    MoveList moves;
    generate_pseudo_legal(pos, moves);
    order(pos, moves, ply);

    int best = -INF;
    int legal = 0;
    for (const Move move : moves) {
        pos.make_move(move);
        if (pos.is_attacked_by(pos.king_square(us), us ^ 1)) {
            pos.unmake_move();
            continue;
        }
        ++legal;
        const int score = -negamax(pos, depth - 1, -beta, -alpha, ply + 1);
        pos.unmake_move();

        if (score > best) {
            best = score;
            if (score > alpha) {
                alpha = score;
                update_pv(ply, move);
                if (alpha >= beta) break;
            }
        }
    }

    if (legal == 0) return pos.in_check() ? -MATE + ply : DRAW;
    return best;
}

int SearcherV5::quiescence(Position& pos, int alpha, int beta, int ply) {
    check_limits();
    ++nodes_;
    seldepth_ = std::max(seldepth_, ply);

    if (ply > 0 && is_draw(pos)) return DRAW;
    if (ply >= MAX_PLY - 1) return evaluator_.evaluate(pos);

    const Color us = pos.side_to_move();
    const bool in_check = pos.in_check();

    int best;
    MoveList moves;
    if (in_check) {
        // Every evasion must be searched; standing pat would ignore the check.
        best = -INF;
        generate_pseudo_legal(pos, moves);
    } else {
        best = evaluator_.evaluate(pos);
        if (best >= beta) return best;
        alpha = std::max(alpha, best);
        generate_pseudo_legal_captures(pos, moves);
    }
    order(pos, moves, ply);

    int legal = 0;
    for (const Move move : moves) {
        if (!in_check) {
            const int flags = move_flags(move);
            if (!(flags & PROMOTION_BIT)) {
                // Delta pruning: skip captures that cannot plausibly reach alpha.
                const int gain = flags == EP_CAPTURE
                                     ? VALUE[PAWN]
                                     : VALUE[type_of(pos.piece_on(move_target(move)))];
                if (best + gain + DELTA_MARGIN < alpha) continue;
            }
        }
        pos.make_move(move);
        if (pos.is_attacked_by(pos.king_square(us), us ^ 1)) {
            pos.unmake_move();
            continue;
        }
        ++legal;
        const int score = -quiescence(pos, -beta, -alpha, ply + 1);
        pos.unmake_move();

        if (score > best) {
            best = score;
            if (score > alpha) {
                alpha = score;
                if (alpha >= beta) break;
            }
        }
    }

    if (in_check && legal == 0) return -MATE + ply;
    return best;
}

// --- v6 to v8.1 -----------------------------------------------------------------------------

SearcherV6::SearcherV6(Evaluator& evaluator, int hash_mb, SearcherV6Config config)
    : SearcherBase(evaluator), config_(config), tt_(hash_mb, config.tt) {}

SearchResult SearcherV6::search(Position& pos, const SearchLimits& limits,
                                const IterationCallback& on_iteration,
                                const SearchSignals& signals) {
    begin(pos, limits, signals);
    tt_.new_search();
    evaluator_.reset(pos);
    const std::size_t root_ply = pos.history().size();

    SearchResult result;
    root_moves_ = legal_root_moves(pos, limits, config_.persistent_root_moves);
    if (root_moves_.empty()) {
        result.score = pos.in_check() ? -MATE : DRAW;
        return result;
    }
    result.best_move = root_moves_[0];

    for (int depth = 1; depth < MAX_PLY; ++depth) {
        if (stop_->is_set() || !time_->should_start_iteration(depth)) break;
        seldepth_ = 0;
        int score;
        try {
            score = negamax(pos, depth, -INF, INF, 0);
        } catch (const SearchAborted&) {
            unwind_to(pos, root_ply);
            break;
        }
        auto pv = collect_pv();
        if (!pv.empty()) {
            result.best_move = pv[0];
            result.pv = pv;
        }
        result.score = score;
        result.depth = depth;
        result.seldepth = seldepth_;
        result.nodes = nodes_;
        result.time = time_->elapsed();
        if (on_iteration) on_iteration(result);

        if (is_mate_score(score) && depth >= MATE - std::abs(score)) break;
        // One legal move: depth 1 gives a score and a ponder move; save the clock.
        if (root_moves_.size() == 1 && time_->has_deadline()) break;
    }
    result.nodes = nodes_;
    result.time = time_->elapsed();
    return result;
}

bool SearcherV6::can_use_null_move(const Position& pos, int depth, int beta, int ply, bool is_pv,
                                   bool in_check) const {
    // Passing is unsound in zugzwang, so a side with only pawns and king never passes.
    if (is_pv || in_check || depth < 3 || ply == 0) return false;
    if (is_mate_score(beta)) return false;
    const Color us = pos.side_to_move();
    return (pos.pieces(us, KNIGHT) | pos.pieces(us, BISHOP) | pos.pieces(us, ROOK) |
            pos.pieces(us, QUEEN)) != 0;
}

int SearcherV6::negamax(Position& pos, int depth, int alpha, int beta, int ply) {
    pv_length_[ply] = 0;
    const bool is_pv = beta - alpha > 1;

    if (ply > 0) {
        if (is_draw(pos)) return DRAW;
        alpha = std::max(alpha, -MATE + ply);
        beta = std::min(beta, MATE - ply - 1);
        if (alpha >= beta) return alpha;
    }

    if (depth <= 0 || ply >= MAX_PLY - 1) return quiescence(pos, alpha, beta, ply);

    check_limits();
    ++nodes_;

    Move tt_move = MOVE_NONE;
    if (const auto entry = tt_.probe(pos.key(), ply)) {
        tt_move = entry->move;
        // A PV node needs an exact value, or the PV itself becomes unreliable.
        if (!is_pv && ply > 0 && entry->depth >= depth) {
            if (entry->bound == TT_EXACT) return entry->score;
            if (entry->bound == TT_LOWER && entry->score >= beta) return entry->score;
            if (entry->bound == TT_UPPER && entry->score <= alpha) return entry->score;
        }
    }

    const Color us = pos.side_to_move();
    const bool in_check = pos.in_check();

    if (can_use_null_move(pos, depth, beta, ply, is_pv, in_check)) {
        const int reduction = 2 + depth / 6;
        pos.make_null_move();
        const int score = -negamax(pos, depth - 1 - reduction, -beta, -beta + 1, ply + 1);
        pos.unmake_null_move();
        if (score >= beta) return is_mate_score(score) ? beta : score;
    }

    ordering_.clear_killers(ply + 2);
    MoveList generated;
    Move* moves;
    int count;
    if (ply == 0 && config_.persistent_root_moves) {
        // Sorted in place, so each iteration starts from the previous one's order.
        moves = root_moves_.data();
        count = static_cast<int>(root_moves_.size());
    } else {
        generate_pseudo_legal(pos, generated);
        moves = generated.begin();
        count = generated.size;
    }
    sort_moves(moves, count, [&](Move move) { return ordering_.score(pos, move, ply, tt_move); });

    int best = -INF;
    Move best_move = MOVE_NONE;
    int legal = 0;
    int quiets_tried = 0;
    const int original_alpha = alpha;

    for (int i = 0; i < count; ++i) {
        const Move move = moves[i];
        make(pos, move);
        if (pos.is_attacked_by(pos.king_square(us), us ^ 1)) {
            unmake(pos, move);
            continue;
        }
        ++legal;
        const bool quiet = is_quiet(move);

        int score;
        if (legal == 1) {
            score = -negamax(pos, depth - 1, -beta, -alpha, ply + 1);
        } else {
            int reduction = 0;
            if (quiet && depth >= 3 && !in_check && quiets_tried >= 3) {
                reduction = gen::LMR[std::min(depth, 63)][std::min(quiets_tried, 63)];
                if (is_pv) reduction -= 1;
                reduction = std::max(0, std::min(reduction, depth - 2));
            }
            // Null window first: most moves only need to be shown to be no better.
            score = -negamax(pos, depth - 1 - reduction, -alpha - 1, -alpha, ply + 1);
            if (reduction && score > alpha) {
                score = -negamax(pos, depth - 1, -alpha - 1, -alpha, ply + 1);
            }
            if (alpha < score && score < beta) {
                score = -negamax(pos, depth - 1, -beta, -alpha, ply + 1);
            }
        }

        unmake(pos, move);
        if (quiet) ++quiets_tried;

        if (score > best) {
            best = score;
            best_move = move;
            if (score > alpha) {
                alpha = score;
                update_pv(ply, move);
                if (alpha >= beta) {
                    if (quiet) ordering_.record_cutoff(pos, move, depth, ply);
                    break;
                }
            }
        }
    }

    if (legal == 0) return in_check ? -MATE + ply : DRAW;

    int bound;
    if (best >= beta) {
        bound = TT_LOWER;
    } else if (alpha > original_alpha) {
        bound = TT_EXACT;
    } else {
        bound = TT_UPPER;
    }
    tt_.store(pos.key(), ply, depth, best, bound, best_move);
    return best;
}

int SearcherV6::quiescence(Position& pos, int alpha, int beta, int ply) {
    check_limits();
    ++nodes_;
    seldepth_ = std::max(seldepth_, ply);

    if (ply > 0 && is_draw(pos)) return DRAW;
    if (ply >= MAX_PLY - 1) return evaluator_.evaluate(pos);

    const Color us = pos.side_to_move();
    const bool in_check = pos.in_check();

    int best;
    MoveList moves;
    if (in_check) {
        best = -INF;
        generate_pseudo_legal(pos, moves);
    } else {
        best = evaluator_.evaluate(pos);
        if (best >= beta) return best;
        alpha = std::max(alpha, best);
        generate_pseudo_legal_captures(pos, moves);
    }
    sort_moves(moves.begin(), moves.size,
               [&](Move move) { return ordering_.score(pos, move, ply, MOVE_NONE); });

    int legal = 0;
    for (const Move move : moves) {
        if (!in_check && !(move_flags(move) & PROMOTION_BIT)) {
            const int flags = move_flags(move);
            const int gain =
                flags == EP_CAPTURE ? VALUE[PAWN] : VALUE[type_of(pos.piece_on(move_target(move)))];
            // Delta pruning: even winning this material would not reach alpha.
            if (best + gain + DELTA_MARGIN < alpha) continue;
            // Captures that lose material on the exchange only make quiescence explode.
            const int attacker = VALUE[type_of(pos.piece_on(move_origin(move)))];
            if (!(gain >= attacker || see(pos, move) >= 0)) continue;
        }
        make(pos, move);
        if (pos.is_attacked_by(pos.king_square(us), us ^ 1)) {
            unmake(pos, move);
            continue;
        }
        ++legal;
        const int score = -quiescence(pos, -beta, -alpha, ply + 1);
        unmake(pos, move);

        if (score > best) {
            best = score;
            if (score > alpha) {
                alpha = score;
                if (alpha >= beta) break;
            }
        }
    }

    if (in_check && legal == 0) return -MATE + ply;
    return best;
}

}  // namespace ce
