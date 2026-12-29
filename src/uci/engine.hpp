/**
 * @file engine.hpp
 * @brief The UCI protocol shell.
 *
 * The search runs on a worker thread, so `stop` and `quit` always work. `bestmove` is held
 * back for infinite and ponder searches until `stop` or `ponderhit`, and a `stop` sent
 * before the worker starts is never lost.
 */
#pragma once

#include <atomic>
#include <cstdint>
#include <functional>
#include <memory>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

#include "eval/evaluator.hpp"
#include "eval/nnue_network.hpp"
#include "search/searcher.hpp"

namespace ce
{

class UciEngine
{
public:
    using Writer = std::function<void(const std::string&)>;

    explicit UciEngine(Writer write = {});
    ~UciEngine();
    UciEngine(const UciEngine&) = delete;
    UciEngine& operator=(const UciEngine&) = delete;

    // Process one input line. Returns false when the engine should exit.
    bool handle(const std::string& line);
    void stop_search();

    void cmd_perft(const std::vector<std::string>& args);
    void cmd_bench(const std::vector<std::string>& args);
    void cmd_display();

private:
    static constexpr int DEFAULT_HASH_MB = 16;
    static constexpr int MAX_HASH_MB = 1024;

    void write(const std::string& text);
    std::unique_ptr<Evaluator> make_evaluator() const;
    bool searching() const;

    void cmd_uci();
    void cmd_ucinewgame();
    void cmd_setoption(const std::vector<std::string>& args);
    // The `EvalFile` option: a network file, `built-in` or `classical`.
    void select_evaluation(const std::string& file);
    void cmd_position(const std::vector<std::string>& args);
    void cmd_go(const std::vector<std::string>& args);
    void cmd_ponderhit();
    void cmd_eval();

    // Fills limits.searchmoves from the move strings that are legal here.
    void resolve_searchmoves(SearchLimits& limits);
    void run_search(Position pos, SearchLimits limits, SearchSignals signals);
    void report(const SearchResult& result);
    void emit_bestmove(const SearchResult& result);

    Writer write_raw_;
    std::mutex write_mutex_;

    Position pos_;
    std::int64_t move_overhead_ = 10;
    int hash_mb_ = DEFAULT_HASH_MB;
    // Null when the classical evaluation is selected.
    std::shared_ptr<const nnue::Network> network_;
    std::unique_ptr<Evaluator> evaluator_;
    std::unique_ptr<Searcher> searcher_;  // refers to *evaluator_

    std::thread thread_;
    std::shared_ptr<std::atomic<bool>> thread_done_;
    SearchSignals signals_;
    Event release_bestmove_;
};

// Read UCI commands from stdin until `quit` or end of input.
void uci_loop();

// The executable's entry point: `uci_loop`, or a `perft`/`bench`/`d` subcommand.
int run_main(int argc, char** argv);

}  // namespace ce
