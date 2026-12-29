/**
 * @file test_search.cpp
 * @brief Tests of the search, its limits and stop signals, and the move picker.
 */

#include <gtest/gtest.h>

#include <algorithm>
#include <chrono>
#include <thread>
#include <vector>

#include "eval/classical.hpp"
#include "search/searcher.hpp"

using namespace ce;

namespace
{

SearchResult search(const std::string& fen, SearchLimits limits)
{
    ClassicalEvaluator evaluator;
    Searcher searcher(evaluator, 16);
    Position pos(fen);
    return searcher.search(pos, limits, {}, SearchSignals{});
}

SearchLimits depth(int d)
{
    SearchLimits limits;
    limits.depth = d;
    return limits;
}

}  // namespace

// A change that is only meant to be faster must leave these alone. Update them, and the
// bench total in test_uci.cpp, only with a change that is meant to alter the search.
TEST(Search, DepthThreeNodeCountsAreUnchanged)
{
    struct Case
    {
        const char* fen;
        const char* move;
        std::uint64_t nodes;
    };
    const Case cases[] = {
        {STARTING_FEN, "b1c3", 492},
        {"r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1", "e2a6", 2054},
        {"8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1", "b4f4", 107},
        {"r4rk1/1pp1qppp/p1np1n2/2b1p1B1/2B1P1b1/P1NP1N2/1PP1QPPP/R4RK1 w - - 0 10", "c3d5", 1024},
    };
    for (const auto& c : cases)
    {
        const auto result = search(c.fen, depth(3));
        EXPECT_EQ(move_to_uci(result.best_move), c.move) << c.fen;
        EXPECT_EQ(result.nodes, c.nodes) << c.fen;
    }
}

// The picker has to give the order of a stable sort, with losing captures at the end.
TEST(MovePicker, MatchesAStableSort)
{
    const char* const fens[] = {
        STARTING_FEN,
        "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1",
        "r2q1rk1/pP1p2pp/Q4n2/bbp1p3/Np6/1B3NBn/pPPP1PPP/R3K2R b KQ - 0 1",
        "rnbq1k1r/pp1Pbppp/2p5/8/2B5/8/PPP1NnPP/RNBQK2R w KQ - 1 8",
        "r4rk1/1pp1qppp/p1np1n2/2b1p1B1/2B1P1b1/P1NP1N2/1PP1QPPP/R4RK1 w - - 0 10",
        "4k3/8/8/3q4/4P3/8/8/4K3 b - - 0 1",
    };
    constexpr int PLY = 3;
    int losing_captures = 0;
    for (const char* fen : fens)
    {
        const Position pos(fen);
        MoveList generated;
        generate_pseudo_legal(pos, generated);

        // Two killers, some history, and a table move from the middle of the list.
        OrderingTables ordering;
        MoveList failed;
        int seen = 0;
        for (const Move move : generated)
        {
            if (move_flags(move) & (CAPTURE_BIT | PROMOTION_BIT))
            {
                continue;
            }
            if (++seen % 3 == 0)
            {
                ordering.record_cutoff(pos, move, failed, 1 + seen % 5, PLY);
                failed.clear();
            }
            else
            {
                failed.push(move);
            }
        }
        const Move tt_move = generated[generated.size() / 2];

        struct Expected
        {
            Move move;
            bool loses_material;
            int score;
        };
        std::vector<Expected> expected;
        for (const Move move : generated)
        {
            const MoveScore score =
                ordering.score(pos, move, PLY, tt_move, OrderingTables::continuations(pos));
            const bool loses = score.check_exchange && see(pos, move) < 0;
            losing_captures += loses;
            expected.push_back({move, loses, score.value});
        }
        std::ranges::stable_sort(expected,
                                 [](const Expected& a, const Expected& b)
                                 {
                                     if (a.loses_material != b.loses_material)
                                     {
                                         return b.loses_material;
                                     }
                                     return a.score > b.score;
                                 });

        MovePicker picker(pos, ordering, generated, PLY, tt_move);
        for (const Expected& e : expected)
        {
            ASSERT_EQ(move_to_uci(picker.next()), move_to_uci(e.move)) << fen;
        }
        EXPECT_EQ(picker.next(), MOVE_NONE);
    }
    EXPECT_GT(losing_captures, 5);
}

TEST(OrderingTables, HistoryRewardsCutoffsAndPenalisesFailures)
{
    const Position pos;
    const Move good = encode_move(6, 21);      // g1f3
    const Move bad = encode_move(1, 16);       // b1a3
    const Move untried = encode_move(12, 20);  // e2e3
    constexpr int PLY = 3;
    OrderingTables ordering;
    const auto score_at = [&](Move move, int ply)
    { return ordering.score(pos, move, ply, MOVE_NONE, OrderingTables::continuations(pos)).value; };
    // At another ply, where the moves are not killers.
    const auto score = [&](Move move) { return score_at(move, PLY + 1); };

    ordering.record_cutoff(pos, good, {&bad, 1}, 4, PLY);
    EXPECT_GT(score(good), 0);
    EXPECT_LT(score(bad), 0);
    EXPECT_EQ(score(untried), 0);

    // However often it happens, the scores stay in range and below the killers.
    for (int i = 0; i < 10000; ++i)
    {
        ordering.record_cutoff(pos, good, {&bad, 1}, 60, PLY);
    }
    EXPECT_LT(score(good), score_at(good, PLY));
    EXPECT_LE(score(good), 3 * (1 << 14));
    EXPECT_GE(score(bad), -3 * (1 << 14));

    // Newer results replace older ones.
    for (int i = 0; i < 100; ++i)
    {
        ordering.record_cutoff(pos, bad, {&good, 1}, 60, PLY);
    }
    EXPECT_GT(score(bad), score(good));
}

TEST(OrderingTables, ContinuationHistoryDependsOnTheMovesBefore)
{
    const Move e2e4 = encode_move(12, 28, DOUBLE_PUSH);
    const Move d2d4 = encode_move(11, 27, DOUBLE_PUSH);
    const Move e7e5 = encode_move(52, 36, DOUBLE_PUSH);
    const Move c7c5 = encode_move(50, 34, DOUBLE_PUSH);
    const Move g1f3 = encode_move(6, 21);
    constexpr int PLY = 2;
    OrderingTables ordering;
    const auto after = [](Move first, Move second)
    {
        Position pos;
        pos.make_move(first);
        pos.make_move(second);
        return pos;
    };
    // At another ply, where the move is not a killer.
    const auto score = [&](const Position& pos)
    {
        return ordering.score(pos, g1f3, PLY + 1, MOVE_NONE, OrderingTables::continuations(pos))
            .value;
    };

    ordering.record_cutoff(after(e2e4, e7e5), g1f3, {}, 4, PLY);
    const int same = score(after(e2e4, e7e5));
    const int other_reply = score(after(e2e4, c7c5));
    const int other_moves = score(after(d2d4, c7c5));
    EXPECT_GT(same, other_reply);
    EXPECT_GT(other_reply, other_moves);
    EXPECT_GT(other_moves, 0);  // the plain history

    ordering.clear();
    EXPECT_EQ(score(after(e2e4, e7e5)), 0);
}

TEST(Search, FindsMateInOne)
{
    // Scholar's-mate pattern: Qxf7# is mate in one, so the search must report mate 1.
    const auto result =
        search("r1bqkb1r/pppp1ppp/2n2n2/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR w KQkq - 4 4", depth(4));
    EXPECT_EQ(move_to_uci(result.best_move), "h5f7");
    EXPECT_TRUE(is_mate_score(result.score));
    EXPECT_EQ(mate_distance_in_moves(result.score), 1);
}

// The score jumps from about 14 pawns to a mate, far outside the window around the last score.
TEST(Search, AspirationWindowWidensToAMateScore)
{
    const char* fen = "8/4k1P1/2p5/2P3Pp/1RP5/4p3/6K1/5n2 w - - 0 1";
    EXPECT_FALSE(is_mate_score(search(fen, depth(5)).score));
    const auto result = search(fen, depth(6));
    EXPECT_EQ(move_to_uci(result.best_move), "g7g8q");
    ASSERT_TRUE(is_mate_score(result.score));
    EXPECT_EQ(mate_distance_in_moves(result.score), 2);
}

TEST(Search, NodeLimitIsExactAndPositionIsRestored)
{
    ClassicalEvaluator evaluator;
    Searcher searcher(evaluator, 16);
    Position pos("r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1");
    const std::string before = pos.fen();
    SearchLimits limits;
    limits.nodes = 1000;
    const auto result = searcher.search(pos, limits, {}, SearchSignals{});
    EXPECT_EQ(result.nodes, 1000u);
    EXPECT_NE(result.best_move, MOVE_NONE);
    EXPECT_EQ(pos.fen(), before);
    EXPECT_TRUE(pos.history().empty());
}

TEST(Search, StopSignalSetBeforeStartStillStops)
{
    SearchSignals signals;
    signals.stop->set();
    ClassicalEvaluator evaluator;
    Searcher searcher(evaluator, 16);
    Position pos;
    SearchLimits limits;
    limits.infinite = true;
    const auto result = searcher.search(pos, limits, {}, signals);
    EXPECT_EQ(result.depth, 0);
    EXPECT_NE(result.best_move, MOVE_NONE);
}

TEST(Search, NoLegalMovesReportsMateOrStalemate)
{
    const auto mated = search("7k/6Q1/6K1/8/8/8/8/8 b - - 0 1", depth(3));
    EXPECT_EQ(mated.best_move, MOVE_NONE);
    EXPECT_EQ(mated.score, -MATE);
    const auto stalemate = search("7k/5Q2/6K1/8/8/8/8/8 b - - 0 1", depth(3));
    EXPECT_EQ(stalemate.best_move, MOVE_NONE);
    EXPECT_EQ(stalemate.score, DRAW);
}

TEST(Search, SingleLegalMoveStopsAfterDepthOneOnTheClock)
{
    // White is in check from the rook and Kg2 is the only legal move.
    const std::string fen = "7k/8/8/8/8/8/7P/r6K w - - 0 1";
    SearchLimits timed;
    timed.wtime = timed.btime = 600'000;
    const auto start = std::chrono::steady_clock::now();
    const auto quick = search(fen, timed);
    EXPECT_LT(std::chrono::steady_clock::now() - start, std::chrono::seconds(1));
    EXPECT_EQ(quick.depth, 1);
    EXPECT_EQ(move_to_uci(quick.best_move), "h1g2");

    // An explicit depth is still searched in full.
    EXPECT_EQ(search(fen, depth(4)).depth, 4);
}

TEST(Search, DrawsByHistoryAreSeen)
{
    // Black is a queen up, but the fifty-move rule ends the game after any quiet move.
    const auto fifty = search("7k/8/8/8/8/1q6/8/K7 w - - 99 80", depth(3));
    EXPECT_EQ(fifty.score, DRAW);
}

// Two passes in a row give back the same position. That counts as a repetition, so the second
// pass could refute the first with a draw score whenever beta is above 0.
TEST(Search, NeverPassesTwiceInARow)
{
    class PassWatcher final : public Evaluator
    {
    public:
        int evaluate(const Position& pos) override
        {
            const auto& history = pos.history();
            for (std::size_t i = 0; i < history.size(); ++i)
            {
                const bool pass = history[i].move == MOVE_NONE;
                passes += pass;
                double_passes += pass && i > 0 && history[i - 1].move == MOVE_NONE;
            }
            return classical_.evaluate(pos);
        }
        void reset(const Position& pos) override { classical_.reset(pos); }

        std::uint64_t passes = 0;
        std::uint64_t double_passes = 0;

    private:
        ClassicalEvaluator classical_;
    };

    // Double pushes here allow en passant. A pass gives that right up, so passing twice is not
    // a repetition and the search goes on to positions that the evaluator sees.
    PassWatcher evaluator;
    Searcher searcher(evaluator, 16);
    Position pos("r3k2r/pp1p1ppp/8/4P3/2pP1p2/8/PPP1P1PP/R3K2R w KQkq - 0 1");
    searcher.search(pos, depth(9), {}, SearchSignals{});
    EXPECT_GT(evaluator.passes, 0u);
    EXPECT_EQ(evaluator.double_passes, 0u);
}

TEST(Search, MateOnTheLastMoveBeatsTheFiftyMoveRule)
{
    for (const int d : {1, 3})
    {
        const auto mate = search("7k/8/6K1/8/8/8/8/R7 w - - 99 80", depth(d));
        EXPECT_EQ(move_to_uci(mate.best_move), "a1a8");
        EXPECT_EQ(mate.score, MATE - 1);
    }
    // The same check, but the king can step to h7.
    const auto check = search("7k/8/5K2/8/8/8/8/R7 w - - 99 80", depth(3));
    EXPECT_EQ(check.score, DRAW);
}

// Time left on a clock helps later moves, but what is left of a movetime is lost.
TEST(TimeManager, OnlyAClockKeepsTimeBack)
{
    SearchLimits movetime;
    movetime.movetime = 1000;
    movetime.move_overhead = 0;
    SearchLimits clock;
    clock.wtime = 5000;
    clock.movestogo = 5;  // a soft limit of one second too
    clock.move_overhead = 0;
    TimeManager fixed(movetime, WHITE, nullptr);
    TimeManager saving(clock, WHITE, nullptr);
    EXPECT_TRUE(fixed.should_start_iteration(1));
    EXPECT_TRUE(saving.should_start_iteration(1));

    std::this_thread::sleep_for(std::chrono::milliseconds(600));
    EXPECT_TRUE(fixed.should_start_iteration(2));
    EXPECT_FALSE(saving.should_start_iteration(2));

    std::this_thread::sleep_for(std::chrono::milliseconds(500));
    EXPECT_FALSE(fixed.should_start_iteration(3));
    EXPECT_TRUE(fixed.should_stop());
}
