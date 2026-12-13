// The UCI protocol shell, shared by every version.
//
// The command set, option list, `go` behaviour and output formats follow each version's
// Python uci.py. The threading model and robustness fixes are v8.1's for every version:
// the search runs on a worker thread, `stop` and `quit` always work, `bestmove` is held
// back for infinite and ponder searches until `stop`/`ponderhit`, and a `stop` sent
// before the worker starts is never lost.
#pragma once

#include <functional>
#include <memory>
#include <mutex>
#include <random>
#include <string>
#include <thread>
#include <vector>

#include "core/eval/classical.hpp"
#include "core/search/searcher.hpp"
#include "core/version.hpp"

namespace ce {

class UciEngine {
public:
    using Writer = std::function<void(const std::string&)>;

    explicit UciEngine(const VersionTraits& traits, Writer write = {});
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
    void write(const std::string& text);
    bool searching() const;

    void cmd_uci();
    void cmd_ucinewgame();
    void cmd_setoption(const std::vector<std::string>& args);
    void cmd_position(const std::vector<std::string>& args);
    void cmd_go(const std::vector<std::string>& args);
    void cmd_ponderhit();
    void cmd_eval();

    void run_search(Position pos, SearchLimits limits, SearchSignals signals);
    void run_one_ply(Position pos, SearchLimits limits);
    void report(const SearchResult& result);
    void emit_bestmove(const SearchResult& result);
    std::unique_ptr<Searcher> make_searcher(Evaluator& evaluator, int hash_mb) const;

    const VersionTraits& traits_;
    Writer write_raw_;
    std::mutex write_mutex_;

    Position pos_;
    std::int64_t move_overhead_ = 10;
    int hash_mb_ = 16;
    ClassicalEvaluator evaluator_;
    std::unique_ptr<Searcher> searcher_;
    std::mt19937_64 rng_;

    std::thread thread_;
    std::shared_ptr<std::atomic<bool>> thread_done_;
    SearchSignals signals_;
    Event release_bestmove_;
};

// Read UCI commands from stdin until `quit` or end of input.
void uci_loop(const VersionTraits& traits);

// The executable's entry point: `uci_loop`, or a `perft`/`bench`/`d` subcommand.
int run_main(const VersionTraits& traits, int argc, char** argv);

}  // namespace ce
