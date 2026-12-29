/**
 * @file test_uci.cpp
 * @brief Tests of the UCI protocol.
 */

#include <gtest/gtest.h>

#include <chrono>
#include <mutex>
#include <thread>

#include "uci/engine.hpp"

using namespace ce;

namespace
{

class Capture
{
public:
    UciEngine::Writer writer()
    {
        return [this](const std::string& line)
        {
            std::lock_guard lock(mutex_);
            lines_.push_back(line);
        };
    }
    std::vector<std::string> lines()
    {
        std::lock_guard lock(mutex_);
        return lines_;
    }
    bool has_prefix(const std::string& prefix)
    {
        for (const auto& line : lines())
        {
            if (line.rfind(prefix, 0) == 0)
            {
                return true;
            }
        }
        return false;
    }
    // Wait (bounded) for a line starting with `prefix`.
    bool wait_for(const std::string& prefix, std::chrono::milliseconds timeout)
    {
        const auto deadline = std::chrono::steady_clock::now() + timeout;
        while (std::chrono::steady_clock::now() < deadline)
        {
            if (has_prefix(prefix))
            {
                return true;
            }
            std::this_thread::sleep_for(std::chrono::milliseconds(5));
        }
        return has_prefix(prefix);
    }

private:
    std::mutex mutex_;
    std::vector<std::string> lines_;
};

}  // namespace

TEST(Uci, HandshakeListsTheOptions)
{
    Capture out;
    UciEngine engine(out.writer());
    engine.handle("uci");
    EXPECT_TRUE(out.has_prefix("id name chess-engine "));
    EXPECT_TRUE(out.has_prefix("option name Hash type spin default 16 min 1 max 1024"));
    EXPECT_TRUE(out.has_prefix("option name Ponder type check default false"));
    EXPECT_TRUE(out.has_prefix("option name EvalFile type string default classical"));
    EXPECT_EQ(out.lines().back(), "uciok");
}

TEST(Uci, IllegalMoveIsReported)
{
    Capture out;
    UciEngine engine(out.writer());
    engine.handle("position startpos moves e2e4 e7e5 e1e3");
    const auto lines = out.lines();
    ASSERT_EQ(lines.size(), 1u);
    EXPECT_EQ(lines[0],
              "info string illegal or malformed move 'e1e3' in position "
              "'rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2'");
}

TEST(Uci, DisplayAndEvalFormats)
{
    Capture out;
    UciEngine engine(out.writer());
    engine.handle("position startpos moves e2e4");
    engine.handle("d");
    engine.handle("eval");
    const auto lines = out.lines();
    EXPECT_EQ(lines[0], "8 r n b q k b n r");
    EXPECT_EQ(lines[8], "  a b c d e f g h");
    EXPECT_EQ(lines[10], "fen: rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1");
    EXPECT_EQ(lines[12].rfind("legal moves (20): a7a5 a7a6 b7b5", 0), 0u);
    EXPECT_EQ(lines[13], "in check: no");
    EXPECT_EQ(lines[14].rfind("score ", 0), 0u);
}

// The fixed-depth node count: see DepthThreeNodeCountsAreUnchanged in test_search.cpp.
TEST(Uci, BenchNodeCountIsUnchanged)
{
    Capture out;
    UciEngine engine(out.writer());
    engine.handle("bench");
    EXPECT_TRUE(out.has_prefix("bench depth 4 nodes 7226 ")) << out.lines().at(4);
}

TEST(Uci, EvalFileKeepsTheEvaluationWhenItCannotLoad)
{
    Capture out;
    UciEngine engine(out.writer());
    engine.handle("setoption name EvalFile value no/such file.nnue");
    engine.handle("eval");
    const auto lines = out.lines();
    ASSERT_EQ(lines.size(), 2u);
    EXPECT_EQ(lines[0],
              "info string EvalFile 'no/such file.nnue': cannot open the file; "
              "keeping the current evaluation");
    EXPECT_EQ(lines[1], "score 14 cp (side to move)");
}

TEST(Uci, InfiniteSearchHoldsBestmoveUntilStop)
{
    Capture out;
    UciEngine engine(out.writer());
    engine.handle("position fen 7k/8/6K1/8/8/8/8/6Q1 w - - 0 1");
    engine.handle("go infinite");
    // A forced mate finishes the search early, but `bestmove` must wait for `stop`.
    ASSERT_TRUE(out.wait_for("info depth", std::chrono::seconds(10)));
    std::this_thread::sleep_for(std::chrono::milliseconds(100));
    EXPECT_FALSE(out.has_prefix("bestmove"));
    engine.handle("stop");
    EXPECT_TRUE(out.has_prefix("bestmove"));
}

TEST(Uci, StopEndsSearchAtOnce)
{
    Capture out;
    UciEngine engine(out.writer());
    engine.handle("go infinite");
    engine.handle("isready");
    engine.handle("stop");
    EXPECT_TRUE(out.has_prefix("readyok"));
    EXPECT_TRUE(out.has_prefix("bestmove "));
}

TEST(Uci, PonderHoldsBestmoveUntilPonderhit)
{
    Capture out;
    UciEngine engine(out.writer());
    engine.handle("position startpos moves e2e4");
    engine.handle("go ponder wtime 2000 btime 2000");
    EXPECT_FALSE(out.wait_for("bestmove", std::chrono::milliseconds(300)));
    engine.handle("ponderhit");
    EXPECT_TRUE(out.wait_for("bestmove ", std::chrono::seconds(10)));
}

TEST(Uci, MovetimeIsHonoured)
{
    Capture out;
    UciEngine engine(out.writer());
    const auto start = std::chrono::steady_clock::now();
    engine.handle("go movetime 300");
    ASSERT_TRUE(out.wait_for("bestmove ", std::chrono::seconds(10)));
    const auto elapsed = std::chrono::steady_clock::now() - start;
    // No new depth starts past half the budget, so finishing a little early is normal.
    EXPECT_GE(elapsed, std::chrono::milliseconds(100));
    EXPECT_LT(elapsed, std::chrono::seconds(5));
}

TEST(Uci, SearchmovesRestrictsTheRoot)
{
    Capture out;
    UciEngine engine(out.writer());
    engine.handle("go depth 3 searchmoves a2a3");
    ASSERT_TRUE(out.wait_for("bestmove ", std::chrono::seconds(10)));
    EXPECT_EQ(out.lines().back().rfind("bestmove a2a3", 0), 0u);
}

TEST(Uci, NumbersPastInt64Saturate)
{
    Capture out;
    UciEngine engine(out.writer());
    engine.handle("setoption name Hash value 99999999999999999999");
    engine.handle("setoption name Move Overhead value 99999999999999999999");
    engine.handle("isready");
    EXPECT_TRUE(out.has_prefix("readyok"));
    // A saturated overhead leaves the 1 ms floor, even against a negative movetime.
    engine.handle("go movetime -5");
    EXPECT_TRUE(out.wait_for("bestmove ", std::chrono::seconds(10)));
}
