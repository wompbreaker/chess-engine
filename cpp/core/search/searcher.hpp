// Iterative-deepening negamax searchers.
//
// SearcherV5 is the v5 search: alpha-beta, quiescence, PV-first and MVV-LVA ordering.
// SearcherV6 is the v6 search (TT, SEE/killers/history ordering, null move, LMR), which
// v7, v8 and v8.1 reuse. From v7 the root move list is generated once and re-sorted in
// place every iteration; v6 regenerated it each time, which can order ties differently.
//
// Both include the v8.1 robustness fixes: exact node limits, per-search stop signals, and
// unwinding the position after an aborted search.
#pragma once

#include <array>
#include <memory>
#include <optional>
#include <vector>

#include "core/eval/evaluator.hpp"
#include "core/movegen.hpp"
#include "core/search/common.hpp"
#include "core/search/ordering.hpp"
#include "core/search/time_manager.hpp"
#include "core/search/tt.hpp"

namespace ce {

class Searcher {
public:
    virtual ~Searcher() = default;
    virtual SearchResult search(Position& pos, const SearchLimits& limits,
                                const IterationCallback& on_iteration,
                                const SearchSignals& signals) = 0;
    // `ucinewgame` and `Clear Hash`.
    virtual void new_game() {}
    virtual void resize_hash(int /*megabytes*/) {}
    virtual int hashfull() const { return 0; }
};

// Shared iterative-deepening scaffolding: PV table, limits and unwinding.
class SearcherBase : public Searcher {
protected:
    explicit SearcherBase(Evaluator& evaluator) : evaluator_(evaluator) {}

    void begin(const Position& pos, const SearchLimits& limits, const SearchSignals& signals);
    void check_limits();
    void unwind_to(Position& pos, std::size_t root_ply);
    bool is_draw(const Position& pos) const;
    void update_pv(int ply, Move move);
    std::vector<Move> collect_pv() const;
    std::vector<Move> legal_root_moves(Position& pos, const SearchLimits& limits,
                                       bool notify_evaluator);
    void make(Position& pos, Move move) {
        pos.make_move(move);
        evaluator_.on_make(pos, move);
    }
    void unmake(Position& pos, Move move) {
        pos.unmake_move();
        evaluator_.on_unmake(pos, move);
    }

    Evaluator& evaluator_;
    std::uint64_t nodes_ = 0;
    int seldepth_ = 0;
    std::optional<std::int64_t> max_nodes_;
    std::shared_ptr<Event> stop_;
    std::unique_ptr<TimeManager> time_;
    std::array<std::array<Move, MAX_PLY>, MAX_PLY + 1> pv_{};
    std::array<int, MAX_PLY + 1> pv_length_{};
};

class SearcherV5 final : public SearcherBase {
public:
    explicit SearcherV5(Evaluator& evaluator) : SearcherBase(evaluator) {}

    SearchResult search(Position& pos, const SearchLimits& limits,
                        const IterationCallback& on_iteration,
                        const SearchSignals& signals) override;

private:
    int negamax(Position& pos, int depth, int alpha, int beta, int ply);
    int quiescence(Position& pos, int alpha, int beta, int ply);
    void order(const Position& pos, MoveList& moves, int ply) const;

    std::vector<Move> previous_pv_;
};

struct SearcherV6Config {
    bool persistent_root_moves = true;
    TTConfig tt;
};

class SearcherV6 final : public SearcherBase {
public:
    SearcherV6(Evaluator& evaluator, int hash_mb, SearcherV6Config config);

    SearchResult search(Position& pos, const SearchLimits& limits,
                        const IterationCallback& on_iteration,
                        const SearchSignals& signals) override;
    void new_game() override {
        tt_.clear();
        ordering_.clear();
    }
    void resize_hash(int megabytes) override { tt_.resize(megabytes); }
    int hashfull() const override { return tt_.hashfull(); }

private:
    int negamax(Position& pos, int depth, int alpha, int beta, int ply);
    int quiescence(Position& pos, int alpha, int beta, int ply);
    bool can_use_null_move(const Position& pos, int depth, int beta, int ply, bool is_pv,
                           bool in_check) const;

    SearcherV6Config config_;
    TranspositionTable tt_;
    OrderingTables ordering_;
    std::vector<Move> root_moves_;
};

}  // namespace ce
