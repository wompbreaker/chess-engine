#include "core/uci/engine.hpp"

#include <algorithm>
#include <chrono>
#include <cstdio>
#include <iostream>
#include <limits>

#include "core/eval/material.hpp"
#include "core/movegen.hpp"
#include "core/perft.hpp"
#include "core/pyutil.hpp"

#ifndef _WIN32
#include <csignal>
#endif

namespace ce {

namespace {

const char* const BENCH_POSITIONS[] = {
    STARTING_FEN,
    "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1",
    "8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1",
    "r4rk1/1pp1qppp/p1np1n2/2b1p1B1/2B1P1b1/P1NP1N2/1PP1QPPP/R4RK1 w - - 0 10",
};

void print_line(const std::string& text) {
    // GUIs read line by line, so unflushed output looks like a hung engine.
    std::fwrite(text.data(), 1, text.size(), stdout);
    std::fputc('\n', stdout);
    std::fflush(stdout);
}

double seconds_since(std::chrono::steady_clock::time_point start) {
    return std::chrono::duration<double>(std::chrono::steady_clock::now() - start).count();
}

std::string fixed3(double value) {
    char buffer[64];
    std::snprintf(buffer, sizeof buffer, "%.3f", value);
    return buffer;
}

std::string right_align(std::uint64_t value, std::size_t width) {
    std::string text = std::to_string(value);
    return text.size() >= width ? text : std::string(width - text.size(), ' ') + text;
}

std::int64_t per_second(std::uint64_t count, double elapsed) {
    return static_cast<std::int64_t>(static_cast<double>(count) / elapsed);
}

std::vector<std::string> slice(const std::vector<std::string>& items, std::size_t from,
                               std::size_t to = std::string::npos) {
    to = std::min(to, items.size());
    if (from >= to) return {};
    return {items.begin() + static_cast<std::ptrdiff_t>(from),
            items.begin() + static_cast<std::ptrdiff_t>(to)};
}

std::size_t index_of(const std::vector<std::string>& items, const std::string& value) {
    return static_cast<std::size_t>(std::find(items.begin(), items.end(), value) - items.begin());
}

bool contains(const std::vector<std::string>& items, const std::string& value) {
    return index_of(items, value) < items.size();
}

std::string strip(const std::string& text) {
    const auto parts = py::split(text);
    if (parts.empty()) return "";
    const auto begin = text.find(parts.front());
    const auto end = text.rfind(parts.back()) + parts.back().size();
    return text.substr(begin, end - begin);
}

// ``int(text)`` for a string that already passed ``isdigit``. Python's ints are
// unbounded, so a value past int64 saturates instead of failing.
std::int64_t saturated_int(const std::string& text) {
    return py::parse_int(text).value_or(std::numeric_limits<std::int64_t>::max());
}

// A perft or bench depth: anything past int is far beyond what could ever finish.
int saturated_depth(const std::string& text) {
    return static_cast<int>(
        std::min<std::int64_t>(saturated_int(text), std::numeric_limits<int>::max()));
}

}  // namespace

UciEngine::UciEngine(const VersionTraits& traits, Writer write)
    : traits_(traits),
      write_raw_(write ? std::move(write) : Writer(print_line)),
      rng_(std::random_device{}()) {
    searcher_ = make_searcher(evaluator_, hash_mb_);
}

UciEngine::~UciEngine() { stop_search(); }

std::unique_ptr<Searcher> UciEngine::make_searcher(Evaluator& evaluator, int hash_mb) const {
    switch (traits_.brain) {
        case Brain::SearchV5: return std::make_unique<SearcherV5>(evaluator);
        case Brain::SearchV6:
            return std::make_unique<SearcherV6>(evaluator, hash_mb, traits_.searcher_v6_config());
        default: return nullptr;
    }
}

void UciEngine::write(const std::string& text) {
    // The search thread and the main thread both emit lines; never interleave them.
    std::lock_guard lock(write_mutex_);
    write_raw_(text);
}

bool UciEngine::searching() const {
    return thread_.joinable() && thread_done_ && !thread_done_->load();
}

void UciEngine::stop_search() {
    if (!thread_.joinable()) return;
    signals_.stop->set();
    release_bestmove_.set();
    thread_.join();
}

bool UciEngine::handle(const std::string& line) {
    const auto tokens = py::split(line);
    if (tokens.empty()) return true;
    const std::string& command = tokens[0];
    const auto args = slice(tokens, 1);

    if (command == "quit" || command == "exit") {
        stop_search();
        return false;
    }

    if (command == "uci") {
        cmd_uci();
    } else if (command == "isready") {
        // Must answer even mid-search, which is why the search runs elsewhere.
        write("readyok");
    } else if (command == "ucinewgame") {
        cmd_ucinewgame();
    } else if (command == "setoption") {
        cmd_setoption(args);
    } else if (command == "debug") {
        // Accepted and ignored, as in every Python version.
    } else if (command == "position") {
        cmd_position(args);
    } else if (command == "go") {
        cmd_go(args);
    } else if (command == "stop") {
        stop_search();
    } else if (command == "ponderhit" && traits_.full_uci()) {
        cmd_ponderhit();
    } else if (command == "d") {
        cmd_display();
    } else if (command == "eval") {
        cmd_eval();
    } else if (command == "perft") {
        cmd_perft(args);
    } else if (command == "bench") {
        cmd_bench(args);
    } else {
        write("info string unknown command: " + strip(line));
    }
    return true;
}

void UciEngine::cmd_uci() {
    write("id name chess-engine " + std::string(traits_.python_version) + " (C++ " +
          std::string(traits_.tag) + ")");
    write("id author chess-engine");
    write("option name Hash type spin default 16 min 1 max 1024");
    if (traits_.full_uci()) write("option name Threads type spin default 1 min 1 max 1");
    write("option name Move Overhead type spin default 10 min 0 max 5000");
    if (traits_.full_uci()) {
        write("option name Ponder type check default false");
        write("option name Clear Hash type button");
    }
    write("uciok");
}

void UciEngine::cmd_ucinewgame() {
    stop_search();
    pos_ = Position();
    evaluator_.reset(pos_);
    if (searcher_) searcher_->new_game();
}

void UciEngine::cmd_setoption(const std::vector<std::string>& args) {
    if (!contains(args, "name")) return;
    const std::size_t name_at = index_of(args, "name");
    std::string name;
    std::string value;
    if (contains(args, "value")) {
        const std::size_t value_at = index_of(args, "value");
        name = py::lower(py::join(slice(args, name_at + 1, value_at), " "));
        value = py::join(slice(args, value_at + 1), " ");
    } else {
        name = py::lower(py::join(slice(args, name_at + 1), " "));
    }

    // Hidden, for reproducible tests: seeds the tie-break of the one-ply versions.
    if (name == "seed") {
        if (const auto seed = py::parse_int(value)) {
            // The one-ply versions draw from rng_ on the search thread.
            stop_search();
            rng_.seed(static_cast<std::uint64_t>(*seed));
        }
        return;
    }

    if (!traits_.at_least(Version::V5)) return;  // v3.5 and v4 implemented no options
    if (!traits_.full_uci() && !contains(args, "value")) return;

    if (name == "move overhead" && py::isdigit(value)) {
        move_overhead_ = saturated_int(value);
    } else if (name == "hash" && py::isdigit(value) && traits_.has_tt()) {
        // Resizing swaps the table out from under a running search.
        stop_search();
        const auto requested = saturated_int(value);
        hash_mb_ = static_cast<int>(std::clamp<std::int64_t>(requested, 1, 1024));
        searcher_->resize_hash(hash_mb_);
    } else if (!traits_.full_uci()) {
        return;
    } else if (name == "clear hash") {
        stop_search();
        searcher_->new_game();
    } else if (name == "threads" && value != "" && value != "1") {
        write("info string only one search thread is supported");
    }
}

void UciEngine::cmd_position(const std::vector<std::string>& args) {
    stop_search();
    if (args.empty()) return;
    std::string fen;
    std::vector<std::string> rest;
    if (args[0] == "startpos") {
        fen = STARTING_FEN;
        rest = slice(args, 1);
    } else if (args[0] == "fen") {
        std::vector<std::string> fen_tokens;
        for (std::size_t index = 1; index < args.size(); ++index) {
            if (args[index] == "moves") {
                rest = slice(args, index);
                break;
            }
            fen_tokens.push_back(args[index]);
        }
        fen = py::join(fen_tokens, " ");
    } else {
        write("info string malformed position command: " + py::join(args, " "));
        return;
    }

    try {
        pos_ = Position(fen);
    } catch (const FenError& error) {
        write(std::string("info string ") + error.what());
        return;
    }

    if (!rest.empty() && rest[0] == "moves") {
        for (std::size_t index = 1; index < rest.size(); ++index) {
            try {
                pos_.make_move(move_from_uci(pos_, rest[index]));
            } catch (const FenError& error) {
                write(std::string("info string ") + error.what());
                return;
            }
        }
    }
}

void UciEngine::cmd_go(const std::vector<std::string>& args) {
    if (contains(args, "perft")) {
        cmd_perft(slice(args, index_of(args, "perft") + 1));
        return;
    }

    stop_search();
    SearchLimits limits = SearchLimits::parse(args, move_overhead_, traits_.full_uci());
    if (!limits.searchmoves_uci.empty()) {
        std::vector<Move> legal = generate_legal(pos_);
        for (const auto& uci : limits.searchmoves_uci) {
            const auto found = std::find_if(legal.begin(), legal.end(),
                                            [&](Move move) { return move_to_uci(move) == uci; });
            if (found != legal.end()) {
                limits.searchmoves.push_back(*found);
            } else {
                write("info string ignoring unknown searchmove " + uci);
            }
        }
    }

    release_bestmove_.clear();
    signals_ = SearchSignals{};
    thread_done_ = std::make_shared<std::atomic<bool>>(false);
    // The search gets its own copy, so a later `position` cannot change its board.
    Position snapshot = pos_;
    auto done = thread_done_;
    if (searcher_) {
        thread_ = std::thread([this, snapshot, limits, signals = signals_, done]() mutable {
            run_search(std::move(snapshot), std::move(limits), std::move(signals));
            done->store(true);
        });
    } else {
        thread_ = std::thread([this, snapshot, limits, done]() mutable {
            run_one_ply(std::move(snapshot), std::move(limits));
            done->store(true);
        });
    }
}

void UciEngine::cmd_ponderhit() {
    // The opponent played the move being pondered on; switch to the real clock.
    signals_.ponderhit->set();
    release_bestmove_.set();
}

void UciEngine::cmd_eval() {
    if (searching()) {
        write("info string eval unavailable during search");
        return;
    }
    if (traits_.brain == Brain::OnePlyMaterial) {
        write("material " + std::to_string(material_balance(pos_)) + " cp (side to move)");
        return;
    }
    evaluator_.reset(pos_);
    write("score " + std::to_string(evaluator_.evaluate(pos_)) + " cp (side to move)");
}

void UciEngine::run_search(Position pos, SearchLimits limits, SearchSignals signals) {
    try {
        const SearchResult result =
            searcher_->search(pos, limits, [this](const SearchResult& r) { report(r); }, signals);
        if (limits.ponder || limits.infinite) {
            // The protocol forbids `bestmove` while pondering or during an infinite
            // search, even one that finished early. Hold it until `ponderhit` or `stop`.
            release_bestmove_.wait();
        }
        emit_bestmove(result);
    } catch (const std::exception& error) {
        write(std::string("info string search failed: ") + error.what());
        write("bestmove 0000");
    }
}

void UciEngine::run_one_ply(Position pos, SearchLimits limits) {
    const auto start = std::chrono::steady_clock::now();
    Move move = MOVE_NONE;
    int best_score = 0;
    std::size_t nodes = 0;

    const std::vector<Move> moves = generate_legal(pos);
    if (!moves.empty()) {
        best_score = -1'000'000'000;
        std::vector<Move> best;
        for (const Move candidate : moves) {
            pos.make_move(candidate);
            const int score = traits_.brain == Brain::OnePlyMaterial ? -material_balance(pos)
                                                                     : -evaluator_.evaluate(pos);
            pos.unmake_move();
            if (score > best_score) {
                best_score = score;
                best = {candidate};
            } else if (score == best_score) {
                best.push_back(candidate);
            }
        }
        std::uniform_int_distribution<std::size_t> pick(0, best.size() - 1);
        move = best[pick(rng_)];
        nodes = moves.size();
    }

    const double elapsed = std::max(seconds_since(start), 1e-9);
    write("info depth 1 score cp " + std::to_string(best_score) + " nodes " +
          std::to_string(nodes) + " nps " + std::to_string(per_second(nodes, elapsed)) + " time " +
          std::to_string(static_cast<std::int64_t>(elapsed * 1000)) + " pv " + move_to_uci(move));
    if (limits.infinite) release_bestmove_.wait();
    write("bestmove " + move_to_uci(move));
}

void UciEngine::report(const SearchResult& result) {
    const std::string score = is_mate_score(result.score)
                                  ? "mate " + std::to_string(mate_distance_in_moves(result.score))
                                  : "cp " + std::to_string(result.score);
    const double elapsed = std::max(result.time, 1e-9);
    std::vector<std::string> pv;
    for (const Move move : result.pv) pv.push_back(move_to_uci(move));
    std::string line = "info depth " + std::to_string(result.depth) + " seldepth " +
                       std::to_string(result.seldepth) + " score " + score + " nodes " +
                       std::to_string(result.nodes) + " nps " +
                       std::to_string(per_second(result.nodes, elapsed)) + " ";
    if (traits_.has_tt()) line += "hashfull " + std::to_string(searcher_->hashfull()) + " ";
    line += "time " + std::to_string(static_cast<std::int64_t>(elapsed * 1000)) + " pv " +
            py::join(pv, " ");
    write(line);
}

void UciEngine::emit_bestmove(const SearchResult& result) {
    if (result.best_move == MOVE_NONE) {
        write("bestmove 0000");
        return;
    }
    std::string line = "bestmove " + move_to_uci(result.best_move);
    if (result.pv.size() > 1) line += " ponder " + move_to_uci(result.pv[1]);
    write(line);
}

void UciEngine::cmd_display() {
    std::string board = pos_.to_string();
    std::size_t start = 0;
    while (start <= board.size()) {
        const std::size_t end = board.find('\n', start);
        write(board.substr(start, end == std::string::npos ? std::string::npos : end - start));
        if (end == std::string::npos) break;
        start = end + 1;
    }
    std::vector<std::string> legal;
    for (const Move move : generate_legal(pos_)) legal.push_back(move_to_uci(move));
    std::sort(legal.begin(), legal.end());
    write("legal moves (" + std::to_string(legal.size()) + "): " + py::join(legal, " "));
    write(std::string("in check: ") + (pos_.in_check() ? "True" : "False"));
}

void UciEngine::cmd_perft(const std::vector<std::string>& args) {
    const int depth =
        !args.empty() && py::isdigit(args[0]) ? saturated_depth(args[0]) : 1;
    const auto start = std::chrono::steady_clock::now();
    const auto counts = divide(pos_, depth);
    const double elapsed = std::max(seconds_since(start), 1e-9);
    std::uint64_t total = 0;
    for (const auto& [uci, count] : counts) {
        write(uci + ": " + std::to_string(count));
        total += count;
    }
    write("");
    write("nodes " + std::to_string(total) + " time " + fixed3(elapsed) + "s nps " +
          std::to_string(per_second(total, elapsed)));
}

void UciEngine::cmd_bench(const std::vector<std::string>& args) {
    const bool perft_bench = searcher_ == nullptr;
    const int default_depth = perft_bench ? 3 : 4;
    const int depth = !args.empty() && py::isdigit(args[0])
                          ? saturated_depth(args[0])
                          : default_depth;
    std::uint64_t total = 0;
    const auto start = std::chrono::steady_clock::now();
    for (const char* fen : BENCH_POSITIONS) {
        Position pos(fen);
        if (perft_bench) {
            total += perft(pos, depth);
            continue;
        }
        ClassicalEvaluator evaluator;
        auto searcher = make_searcher(evaluator, hash_mb_);
        SearchLimits limits;
        limits.depth = depth;
        const SearchResult result = searcher->search(pos, limits, {}, SearchSignals{});
        total += result.nodes;
        write(move_to_uci(result.best_move) + "  " + right_align(result.nodes, 9) + "  " + fen);
    }
    const double elapsed = std::max(seconds_since(start), 1e-9);
    write("bench depth " + std::to_string(depth) + " nodes " + std::to_string(total) + " time " +
          fixed3(elapsed) + "s");
    write("nps " + std::to_string(per_second(total, elapsed)));
}

void uci_loop(const VersionTraits& traits) {
    UciEngine engine(traits);
    std::string line;
    while (std::getline(std::cin, line)) {
        if (!engine.handle(line)) break;
    }
    engine.stop_search();
}

int run_main(const VersionTraits& traits, int argc, char** argv) {
#ifndef _WIN32
    // A reader closing the pipe (`| head`, or a GUI exiting) must not kill us mid-write.
    std::signal(SIGPIPE, SIG_IGN);
#endif
    std::vector<std::string> args(argv + 1, argv + argc);
    if (args.empty()) {
        uci_loop(traits);
        return 0;
    }
    UciEngine engine(traits);
    const auto rest = slice(args, 1);
    if (args[0] == "perft") {
        engine.cmd_perft(rest);
    } else if (args[0] == "bench") {
        engine.cmd_bench(rest);
    } else if (args[0] == "d") {
        engine.cmd_display();
    } else {
        std::fprintf(stderr, "usage: chess-engine-%s [perft <depth> | bench <depth> | d]\n",
                     std::string(traits.tag).c_str());
        return 2;
    }
    return 0;
}

}  // namespace ce
