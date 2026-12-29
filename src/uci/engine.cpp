/**
 * @file engine.cpp
 * @brief UCI command handling, the search thread and the command line.
 */

#include "uci/engine.hpp"

#include <algorithm>
#include <chrono>
#include <cstdio>
#include <iostream>
#include <limits>
#include <unordered_map>
#include <utility>

#include "eval/classical.hpp"
#include "eval/nnue.hpp"
#include "movegen.hpp"
#include "perft.hpp"
#include "text.hpp"

#ifndef _WIN32
#include <csignal>
#endif

namespace ce
{

namespace
{

const char* const BENCH_POSITIONS[] = {
    STARTING_FEN,
    "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1",
    "8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1",
    "r4rk1/1pp1qppp/p1np1n2/2b1p1B1/2B1P1b1/P1NP1N2/1PP1QPPP/R4RK1 w - - 0 10",
};

// The values of `EvalFile` that select the compiled-in network and the hand-written evaluation.
constexpr const char* BUILT_IN = "built-in";
constexpr const char* CLASSICAL = "classical";

void print_line(const std::string& text)
{
    // GUIs read line by line, so unflushed output looks like a hung engine.
    std::fwrite(text.data(), 1, text.size(), stdout);
    std::fputc('\n', stdout);
    std::fflush(stdout);
}

double seconds_since(std::chrono::steady_clock::time_point start)
{
    return std::chrono::duration<double>(std::chrono::steady_clock::now() - start).count();
}

std::string fixed3(double value)
{
    char buffer[64];
    std::snprintf(buffer, sizeof buffer, "%.3f", value);
    return buffer;
}

std::string right_align(std::uint64_t value, std::size_t width)
{
    std::string text = std::to_string(value);
    return text.size() >= width ? text : std::string(width - text.size(), ' ') + text;
}

std::int64_t per_second(std::uint64_t count, double elapsed)
{
    return static_cast<std::int64_t>(static_cast<double>(count) / elapsed);
}

std::vector<std::string> slice(const std::vector<std::string>& items, std::size_t from,
                               std::size_t to = std::string::npos)
{
    to = std::min(to, items.size());
    if (from >= to)
    {
        return {};
    }
    return {items.begin() + static_cast<std::ptrdiff_t>(from),
            items.begin() + static_cast<std::ptrdiff_t>(to)};
}

std::size_t index_of(const std::vector<std::string>& items, const std::string& value)
{
    return static_cast<std::size_t>(std::find(items.begin(), items.end(), value) - items.begin());
}

bool contains(const std::vector<std::string>& items, const std::string& value)
{
    return index_of(items, value) < items.size();
}

std::string strip(const std::string& text)
{
    const auto parts = text::split(text);
    if (parts.empty())
    {
        return "";
    }
    const auto begin = text.find(parts.front());
    const auto end = text.rfind(parts.back()) + parts.back().size();
    return text.substr(begin, end - begin);
}

// A non-negative number, or `fallback` when `args` does not start with one.
int depth_argument(const std::vector<std::string>& args, int fallback)
{
    const auto value = args.empty() ? std::nullopt : text::parse_int(args[0]);
    if (!value || *value < 0)
    {
        return fallback;
    }
    return static_cast<int>(std::min<std::int64_t>(*value, std::numeric_limits<int>::max()));
}

}  // namespace

UciEngine::UciEngine(Writer write)
    : write_raw_(write ? std::move(write) : Writer(print_line)),
      network_(nnue::built_in_network()),
      evaluator_(make_evaluator()),
      searcher_(std::make_unique<Searcher>(*evaluator_, hash_mb_))
{
}

UciEngine::~UciEngine() { stop_search(); }

void UciEngine::write(const std::string& text)
{
    // The search thread and the main thread both emit lines; never interleave them.
    std::lock_guard lock(write_mutex_);
    write_raw_(text);
}

std::unique_ptr<Evaluator> UciEngine::make_evaluator() const
{
    if (network_)
    {
        return std::make_unique<NnueEvaluator>(network_);
    }
    return std::make_unique<ClassicalEvaluator>();
}

bool UciEngine::searching() const
{
    return thread_.joinable() && thread_done_ && !thread_done_->load();
}

void UciEngine::stop_search()
{
    if (!thread_.joinable())
    {
        return;
    }
    signals_.stop->set();
    release_bestmove_.set();
    thread_.join();
}

bool UciEngine::handle(const std::string& line)
{
    const auto tokens = text::split(line);
    if (tokens.empty())
    {
        return true;
    }
    const std::string& command = tokens[0];
    const auto args = slice(tokens, 1);

    if (command == "quit" || command == "exit")
    {
        stop_search();
        return false;
    }

    using Args = std::vector<std::string>;
    using Handler = void (*)(UciEngine&, const Args&);
    static const std::unordered_map<std::string, Handler> HANDLERS = {
        {"uci", [](UciEngine& engine, const Args&) { engine.cmd_uci(); }},
        // Must answer even mid-search, which is why the search runs elsewhere.
        {"isready", [](UciEngine& engine, const Args&) { engine.write("readyok"); }},
        {"ucinewgame", [](UciEngine& engine, const Args&) { engine.cmd_ucinewgame(); }},
        {"setoption", [](UciEngine& engine, const Args& a) { engine.cmd_setoption(a); }},
        {"debug", [](UciEngine&, const Args&) {}},  // accepted and ignored
        {"position", [](UciEngine& engine, const Args& a) { engine.cmd_position(a); }},
        {"go", [](UciEngine& engine, const Args& a) { engine.cmd_go(a); }},
        {"stop", [](UciEngine& engine, const Args&) { engine.stop_search(); }},
        {"ponderhit", [](UciEngine& engine, const Args&) { engine.cmd_ponderhit(); }},
        {"d", [](UciEngine& engine, const Args&) { engine.cmd_display(); }},
        {"eval", [](UciEngine& engine, const Args&) { engine.cmd_eval(); }},
        {"perft", [](UciEngine& engine, const Args& a) { engine.cmd_perft(a); }},
        {"bench", [](UciEngine& engine, const Args& a) { engine.cmd_bench(a); }},
    };
    const auto handler = HANDLERS.find(command);
    if (handler == HANDLERS.end())
    {
        write("info string unknown command: " + strip(line));
    }
    else
    {
        handler->second(*this, args);
    }
    return true;
}

void UciEngine::cmd_uci()
{
    write("id name chess-engine " CE_VERSION);
    write("id author chess-engine");
    write("option name Hash type spin default " + std::to_string(DEFAULT_HASH_MB) + " min 1 max " +
          std::to_string(MAX_HASH_MB));
    write("option name Threads type spin default 1 min 1 max 1");
    write("option name Move Overhead type spin default 10 min 0 max 5000");
    write("option name Ponder type check default false");
    write("option name Clear Hash type button");
    write(std::string("option name EvalFile type string default ") + BUILT_IN);
    write("uciok");
}

void UciEngine::cmd_ucinewgame()
{
    stop_search();
    pos_ = Position();
    evaluator_->reset(pos_);
    searcher_->new_game();
}

void UciEngine::cmd_setoption(const std::vector<std::string>& args)
{
    if (!contains(args, "name"))
    {
        return;
    }
    // Without a `value`, index_of gives the end: the name takes the rest and the value is empty.
    const std::size_t name_at = index_of(args, "name");
    const std::size_t value_at = index_of(args, "value");
    const std::string name = text::lower(text::join(slice(args, name_at + 1, value_at), " "));
    const std::string value = text::join(slice(args, value_at + 1), " ");

    const auto number = text::parse_int(value);
    if (name == "move overhead" && number && *number >= 0)
    {
        move_overhead_ = *number;
    }
    else if (name == "hash" && number && *number >= 0)
    {
        // Resizing swaps the table out from under a running search.
        stop_search();
        hash_mb_ = static_cast<int>(std::clamp<std::int64_t>(*number, 1, MAX_HASH_MB));
        searcher_->resize_hash(hash_mb_);
    }
    else if (name == "evalfile")
    {
        select_evaluation(value);
    }
    else if (name == "clear hash")
    {
        stop_search();
        searcher_->new_game();
    }
    else if (name == "threads" && value != "" && value != "1")
    {
        write("info string only one search thread is supported");
    }
}

void UciEngine::select_evaluation(const std::string& file)
{
    stop_search();
    std::shared_ptr<const nnue::Network> network;
    if (file == BUILT_IN)
    {
        network = nnue::built_in_network();
    }
    else if (file != CLASSICAL)
    {
        try
        {
            network = nnue::load_network(file);
        }
        catch (const nnue::NetworkError& error)
        {
            write("info string EvalFile '" + file + "': " + error.what() +
                  "; keeping the current evaluation");
            return;
        }
    }
    network_ = std::move(network);
    // A new searcher too: scores in the hash table come from the old evaluation.
    auto evaluator = make_evaluator();
    searcher_ = std::make_unique<Searcher>(*evaluator, hash_mb_);
    evaluator_ = std::move(evaluator);
    write("info string evaluation: " + file);
}

void UciEngine::cmd_position(const std::vector<std::string>& args)
{
    stop_search();
    if (args.empty())
    {
        return;
    }
    std::string fen;
    std::vector<std::string> rest;
    if (args[0] == "startpos")
    {
        fen = STARTING_FEN;
        rest = slice(args, 1);
    }
    else if (args[0] == "fen")
    {
        const std::size_t moves_at = index_of(args, "moves");
        fen = text::join(slice(args, 1, moves_at), " ");
        rest = slice(args, moves_at);
    }
    else
    {
        write("info string malformed position command: " + text::join(args, " "));
        return;
    }

    try
    {
        pos_ = Position(fen);
        if (!rest.empty() && rest[0] == "moves")
        {
            for (const auto& move : slice(rest, 1))
            {
                pos_.make_move(move_from_uci(pos_, move));
            }
        }
    }
    catch (const FenError& error)
    {
        // The moves before an illegal one stay on the board.
        write(std::string("info string ") + error.what());
    }
}

void UciEngine::resolve_searchmoves(SearchLimits& limits)
{
    if (limits.searchmoves_uci.empty())
    {
        return;
    }
    const std::vector<Move> legal = generate_legal(pos_);
    for (const auto& uci : limits.searchmoves_uci)
    {
        const auto found = std::find_if(legal.begin(), legal.end(),
                                        [&](Move move) { return move_to_uci(move) == uci; });
        if (found != legal.end())
        {
            limits.searchmoves.push_back(*found);
        }
        else
        {
            write("info string ignoring unknown searchmove " + uci);
        }
    }
}

void UciEngine::cmd_go(const std::vector<std::string>& args)
{
    if (contains(args, "perft"))
    {
        cmd_perft(slice(args, index_of(args, "perft") + 1));
        return;
    }

    stop_search();
    SearchLimits limits = SearchLimits::parse(args, move_overhead_);
    resolve_searchmoves(limits);

    release_bestmove_.clear();
    signals_ = SearchSignals{};
    thread_done_ = std::make_shared<std::atomic<bool>>(false);
    // The search gets its own copy, so a later `position` cannot change its board.
    Position snapshot = pos_;
    auto done = thread_done_;
    thread_ = std::thread(
        [this, snapshot, limits, signals = signals_, done]() mutable
        {
            run_search(std::move(snapshot), std::move(limits), std::move(signals));
            done->store(true);
        });
}

void UciEngine::cmd_ponderhit()
{
    // The opponent played the move being pondered on; switch to the real clock.
    signals_.ponderhit->set();
    release_bestmove_.set();
}

void UciEngine::cmd_eval()
{
    if (searching())
    {
        write("info string eval unavailable during search");
        return;
    }
    evaluator_->reset(pos_);
    write("score " + std::to_string(evaluator_->evaluate(pos_)) + " cp (side to move)");
}

void UciEngine::run_search(Position pos, SearchLimits limits, SearchSignals signals)
{
    try
    {
        const SearchResult result =
            searcher_->search(pos, limits, [this](const SearchResult& r) { report(r); }, signals);
        if (limits.ponder || limits.infinite)
        {
            // The protocol forbids `bestmove` while pondering or during an infinite
            // search, even one that finished early. Hold it until `ponderhit` or `stop`.
            release_bestmove_.wait();
        }
        emit_bestmove(result);
    }
    catch (const std::exception& error)
    {
        write(std::string("info string search failed: ") + error.what());
        write("bestmove 0000");
    }
}

void UciEngine::report(const SearchResult& result)
{
    const std::string score = is_mate_score(result.score)
                                  ? "mate " + std::to_string(mate_distance_in_moves(result.score))
                                  : "cp " + std::to_string(result.score);
    const double elapsed = std::max(result.time, 1e-9);
    std::vector<std::string> pv;
    for (const Move move : result.pv)
    {
        pv.push_back(move_to_uci(move));
    }
    std::string line =
        "info depth " + std::to_string(result.depth) + " seldepth " +
        std::to_string(result.seldepth) + " score " + score + " nodes " +
        std::to_string(result.nodes) + " nps " + std::to_string(per_second(result.nodes, elapsed)) +
        " hashfull " + std::to_string(searcher_->hashfull()) + " time " +
        std::to_string(static_cast<std::int64_t>(elapsed * 1000)) + " pv " + text::join(pv, " ");
    write(line);
}

void UciEngine::emit_bestmove(const SearchResult& result)
{
    if (result.best_move == MOVE_NONE)
    {
        write("bestmove 0000");
        return;
    }
    std::string line = "bestmove " + move_to_uci(result.best_move);
    if (result.pv.size() > 1)
    {
        line += " ponder " + move_to_uci(result.pv[1]);
    }
    write(line);
}

void UciEngine::cmd_display()
{
    std::string board = pos_.to_string();
    std::size_t start = 0;
    while (start <= board.size())
    {
        const std::size_t end = board.find('\n', start);
        write(board.substr(start, end - start));
        if (end == std::string::npos)
        {
            break;
        }
        start = end + 1;
    }
    std::vector<std::string> legal;
    for (const Move move : generate_legal(pos_))
    {
        legal.push_back(move_to_uci(move));
    }
    std::sort(legal.begin(), legal.end());
    write("legal moves (" + std::to_string(legal.size()) + "): " + text::join(legal, " "));
    write(std::string("in check: ") + (pos_.in_check() ? "yes" : "no"));
}

void UciEngine::cmd_perft(const std::vector<std::string>& args)
{
    const int depth = depth_argument(args, 1);
    const auto start = std::chrono::steady_clock::now();
    const auto counts = divide(pos_, depth);
    const double elapsed = std::max(seconds_since(start), 1e-9);
    std::uint64_t total = 0;
    for (const auto& [uci, count] : counts)
    {
        write(uci + ": " + std::to_string(count));
        total += count;
    }
    write("");
    write("nodes " + std::to_string(total) + " time " + fixed3(elapsed) + "s nps " +
          std::to_string(per_second(total, elapsed)));
}

void UciEngine::cmd_bench(const std::vector<std::string>& args)
{
    const int depth = depth_argument(args, 4);
    std::uint64_t total = 0;
    const auto start = std::chrono::steady_clock::now();
    for (const char* fen : BENCH_POSITIONS)
    {
        Position pos(fen);
        const auto evaluator = make_evaluator();
        Searcher searcher(*evaluator, hash_mb_);
        SearchLimits limits;
        limits.depth = depth;
        const SearchResult result = searcher.search(pos, limits, {}, SearchSignals{});
        total += result.nodes;
        write(move_to_uci(result.best_move) + "  " + right_align(result.nodes, 9) + "  " + fen);
    }
    const double elapsed = std::max(seconds_since(start), 1e-9);
    write("bench depth " + std::to_string(depth) + " nodes " + std::to_string(total) + " time " +
          fixed3(elapsed) + "s");
    write("nps " + std::to_string(per_second(total, elapsed)));
}

void uci_loop()
{
    UciEngine engine;
    std::string line;
    while (std::getline(std::cin, line))
    {
        if (!engine.handle(line))
        {
            break;
        }
    }
    engine.stop_search();
}

int run_main(int argc, char** argv)
{
#ifndef _WIN32
    // A reader closing the pipe (`| head`, or a GUI exiting) must not kill us mid-write.
    std::signal(SIGPIPE, SIG_IGN);
#endif
    std::vector<std::string> args(argv + 1, argv + argc);
    if (args.empty())
    {
        uci_loop();
        return 0;
    }
    UciEngine engine;
    const auto rest = slice(args, 1);
    if (args[0] == "perft")
    {
        engine.cmd_perft(rest);
    }
    else if (args[0] == "bench")
    {
        engine.cmd_bench(rest);
    }
    else if (args[0] == "d")
    {
        engine.cmd_display();
    }
    else
    {
        std::fprintf(stderr, "usage: chess-engine [perft <depth> | bench <depth> | d]\n");
        return 2;
    }
    return 0;
}

}  // namespace ce
