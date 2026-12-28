/**
 * @file searcher.hpp
 * @brief Iterative-deepening negamax with aspiration windows, a transposition table, quiescence
 * search, futility and reverse futility pruning, null-move pruning, late move pruning, late move
 * reductions and check extensions.
 *
 * Node limits are exact, stop signals belong to one search, and an aborted search puts the
 * caller's position back as it was.
 */
#pragma once

#include <array>
#include <cstddef>
#include <cstdint>
#include <memory>
#include <optional>
#include <vector>

#include "eval/evaluator.hpp"
#include "movegen.hpp"
#include "search/common.hpp"
#include "search/ordering.hpp"
#include "search/time_manager.hpp"
#include "search/tt.hpp"

namespace ce
{

class Searcher
{
public:
    Searcher(Evaluator& evaluator, int hash_mb) : evaluator_(evaluator), tt_(hash_mb) {}

    SearchResult search(Position& pos, const SearchLimits& limits,
                        const IterationCallback& on_iteration, const SearchSignals& signals);
    // `ucinewgame` and `Clear Hash`.
    void new_game()
    {
        tt_.clear();
        ordering_.clear();
    }
    void resize_hash(int megabytes) { tt_.resize(megabytes); }
    int hashfull() const { return tt_.hashfull(); }

private:
    // One iteration, starting with a narrow window around the previous score.
    int search_root(Position& pos, int depth, int previous);
    int negamax(Position& pos, int depth, int alpha, int beta, int ply);
    int quiescence(Position& pos, int alpha, int beta, int ply);
    bool can_use_null_move(const Position& pos, int depth, int beta, int ply, bool is_pv,
                           bool in_check) const;
    static bool can_prune_on_evaluation(int depth, int beta, bool is_pv, bool in_check);
    // Whether the static evaluation has risen since this side last moved.
    bool is_improving(int ply) const;

    // The score when the side to move passes, from a reduced search.
    int null_move_score(Position& pos, int depth, int beta, int ply);
    // Root moves stay sorted, so each iteration starts from the previous one's order.
    void sort_root_moves(const Position& pos, Move tt_move);

    void check_limits();
    void unwind_to(Position& pos, std::size_t root_ply);
    bool is_draw(Position& pos) const;
    void update_pv(int ply, Move move);
    std::vector<Move> collect_pv() const;
    std::vector<Move> legal_root_moves(Position& pos, const SearchLimits& limits);
    void make(Position& pos, Move move)
    {
        pos.make_move(move);
        tt_.prefetch(pos.key());
        evaluator_.on_make(pos, move);
    }
    void unmake(Position& pos, Move move)
    {
        pos.unmake_move();
        evaluator_.on_unmake(pos, move);
    }

    Evaluator& evaluator_;
    TranspositionTable tt_;
    OrderingTables ordering_;
    std::uint64_t nodes_ = 0;
    int seldepth_ = 0;
    std::optional<std::int64_t> max_nodes_;
    std::shared_ptr<Event> stop_;
    std::unique_ptr<TimeManager> time_;
    std::vector<Move> root_moves_;
    std::array<std::array<Move, MAX_PLY>, MAX_PLY + 1> pv_{};
    std::array<int, MAX_PLY + 1> pv_length_{};
    // The static evaluation of each position on the current line.
    std::array<int, MAX_PLY + 1> evaluations_{};
};

}  // namespace ce
