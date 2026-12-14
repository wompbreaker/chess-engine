#include <gtest/gtest.h>

#include <chrono>
#include <mutex>
#include <thread>

#include "core/uci/engine.hpp"

using namespace ce;

namespace {

class Capture {
public:
    UciEngine::Writer writer() {
        return [this](const std::string& line) {
            std::lock_guard lock(mutex_);
            lines_.push_back(line);
        };
    }
    std::vector<std::string> lines() {
        std::lock_guard lock(mutex_);
        return lines_;
    }
    bool has_prefix(const std::string& prefix) {
        for (const auto& line : lines()) {
            if (line.rfind(prefix, 0) == 0) return true;
        }
        return false;
    }
    // Wait (bounded) for a line starting with ``prefix``.
    bool wait_for(const std::string& prefix, std::chrono::milliseconds timeout) {
        const auto deadline = std::chrono::steady_clock::now() + timeout;
        while (std::chrono::steady_clock::now() < deadline) {
            if (has_prefix(prefix)) return true;
            std::this_thread::sleep_for(std::chrono::milliseconds(5));
        }
        return has_prefix(prefix);
    }

private:
    std::mutex mutex_;
    std::vector<std::string> lines_;
};

}  // namespace

TEST(Uci, OptionsDependOnVersion) {
    Capture old_out, new_out;
    {
        UciEngine engine(*find_version("v5"), old_out.writer());
        engine.handle("uci");
        engine.handle("ponderhit");
    }
    {
        UciEngine engine(*find_version("v8.1"), new_out.writer());
        engine.handle("uci");
    }
    EXPECT_FALSE(old_out.has_prefix("option name Ponder"));
    EXPECT_TRUE(old_out.has_prefix("info string unknown command: ponderhit"));
    EXPECT_TRUE(new_out.has_prefix("option name Ponder type check default false"));
    EXPECT_EQ(new_out.lines().back(), "uciok");
}

TEST(Uci, PositionErrorsUsePythonMessages) {
    Capture out;
    UciEngine engine(*find_version("v8.1"), out.writer());
    engine.handle("position startpos moves e2e4 e7e5 e1e3");
    const auto lines = out.lines();
    ASSERT_EQ(lines.size(), 1u);
    EXPECT_EQ(lines[0],
              "info string illegal or malformed move 'e1e3' in position "
              "'rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2'");
}

TEST(Uci, DisplayAndEvalFormats) {
    Capture out;
    UciEngine engine(*find_version("v4"), out.writer());
    engine.handle("position startpos moves e2e4");
    engine.handle("d");
    engine.handle("eval");
    const auto lines = out.lines();
    EXPECT_EQ(lines[0], "8 r n b q k b n r");
    EXPECT_EQ(lines[8], "  a b c d e f g h");
    EXPECT_EQ(lines[10], "fen: rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1");
    EXPECT_EQ(lines[12].rfind("legal moves (20): a7a5 a7a6 b7b5", 0), 0u);
    EXPECT_EQ(lines[13], "in check: False");
    EXPECT_EQ(lines[14].rfind("score ", 0), 0u);

    Capture material;
    UciEngine v35(*find_version("v3.5"), material.writer());
    v35.handle("eval");
    EXPECT_EQ(material.lines()[0], "material 0 cp (side to move)");
}

TEST(Uci, BenchTotalsMatchEachPythonTag) {
    const std::pair<const char*, const char*> expected[] = {
        {"v3.5", "bench depth 3 nodes 199466 "}, {"v4", "bench depth 3 nodes 199466 "},
        {"v5", "bench depth 4 nodes 225394 "},   {"v6", "bench depth 4 nodes 28499 "},
        {"v7", "bench depth 4 nodes 28499 "},    {"v8", "bench depth 4 nodes 28499 "},
        {"v8.1", "bench depth 4 nodes 28499 "},
    };
    for (const auto& [tag, prefix] : expected) {
        Capture out;
        UciEngine engine(*find_version(tag), out.writer());
        engine.handle("bench");
        EXPECT_TRUE(out.has_prefix(prefix))
            << tag << ": " << out.lines().at(out.lines().size() - 2);
    }
}

TEST(Uci, InfiniteSearchHoldsBestmoveUntilStop) {
    Capture out;
    UciEngine engine(*find_version("v8.1"), out.writer());
    engine.handle("position fen 7k/8/6K1/8/8/8/8/6Q1 w - - 0 1");
    engine.handle("go infinite");
    // A forced mate finishes the search early, but `bestmove` must wait for `stop`.
    ASSERT_TRUE(out.wait_for("info depth", std::chrono::seconds(10)));
    std::this_thread::sleep_for(std::chrono::milliseconds(100));
    EXPECT_FALSE(out.has_prefix("bestmove"));
    engine.handle("stop");
    EXPECT_TRUE(out.has_prefix("bestmove"));
}

TEST(Uci, StopEndsSearchOnEveryVersion) {
    for (const auto& traits : VERSIONS) {
        Capture out;
        UciEngine engine(traits, out.writer());
        engine.handle("go infinite");
        engine.handle("isready");
        engine.handle("stop");
        EXPECT_TRUE(out.has_prefix("readyok")) << traits.tag;
        EXPECT_TRUE(out.has_prefix("bestmove ")) << traits.tag;
    }
}

TEST(Uci, OnePlySeedMakesTieBreakReproducible) {
    std::string first;
    for (int run = 0; run < 2; ++run) {
        Capture out;
        UciEngine engine(*find_version("v3.5"), out.writer());
        engine.handle("setoption name Seed value 42");
        engine.handle("go");
        ASSERT_TRUE(out.wait_for("bestmove", std::chrono::seconds(5)));
        engine.stop_search();
        const auto lines = out.lines();
        EXPECT_EQ(lines[0].rfind("info depth 1 score cp 0 nodes 20 ", 0), 0u);
        if (run == 0)
            first = lines.back();
        else
            EXPECT_EQ(lines.back(), first);
    }
}

TEST(Uci, NumbersPastInt64Saturate) {
    // Python's ints are unbounded; the C++ engine must not dereference an empty parse.
    for (const char* version : {"v5", "v8.1"}) {
        Capture out;
        UciEngine engine(*find_version(version), out.writer());
        engine.handle("setoption name Hash value 99999999999999999999");
        engine.handle("setoption name Move Overhead value 99999999999999999999");
        engine.handle("isready");
        EXPECT_TRUE(out.has_prefix("readyok")) << version;
        // A saturated overhead leaves the 1 ms floor, even against a negative movetime.
        engine.handle("go movetime -5");
        EXPECT_TRUE(out.wait_for("bestmove ", std::chrono::seconds(10))) << version;
    }
}
