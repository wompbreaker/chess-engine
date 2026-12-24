#include <gtest/gtest.h>

#include <chrono>

#include "eval/classical.hpp"
#include "search/searcher.hpp"

using namespace ce;

namespace {

SearchResult search(const std::string& fen, SearchLimits limits) {
    ClassicalEvaluator evaluator;
    Searcher searcher(evaluator, 16);
    Position pos(fen);
    return searcher.search(pos, limits, {}, SearchSignals{});
}

SearchLimits depth(int d) {
    SearchLimits limits;
    limits.depth = d;
    return limits;
}

}  // namespace

// A change that is only meant to be faster must leave these alone. Update them, and the
// bench total in test_uci.cpp, only with a change that is meant to alter the search.
TEST(Search, DepthThreeNodeCountsAreUnchanged) {
    struct Case {
        const char* fen;
        const char* move;
        std::uint64_t nodes;
    };
    const Case cases[] = {
        {STARTING_FEN, "b1c3", 543},
        {"r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1", "e2a6", 14717},
        {"8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1", "b4f4", 500},
        {"r4rk1/1pp1qppp/p1np1n2/2b1p1B1/2B1P1b1/P1NP1N2/1PP1QPPP/R4RK1 w - - 0 10", "c3d5", 1518},
    };
    for (const auto& c : cases) {
        const auto result = search(c.fen, depth(3));
        EXPECT_EQ(move_to_uci(result.best_move), c.move) << c.fen;
        EXPECT_EQ(result.nodes, c.nodes) << c.fen;
    }
}

TEST(Search, FindsMateInOne) {
    // Scholar's-mate pattern: Qxf7# is mate in one, so the search must report mate 1.
    const auto result =
        search("r1bqkb1r/pppp1ppp/2n2n2/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR w KQkq - 4 4", depth(4));
    EXPECT_EQ(move_to_uci(result.best_move), "h5f7");
    EXPECT_TRUE(is_mate_score(result.score));
    EXPECT_EQ(mate_distance_in_moves(result.score), 1);
}

TEST(Search, NodeLimitIsExactAndPositionIsRestored) {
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

TEST(Search, StopSignalSetBeforeStartStillStops) {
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

TEST(Search, NoLegalMovesReportsMateOrStalemate) {
    const auto mated = search("7k/6Q1/6K1/8/8/8/8/8 b - - 0 1", depth(3));
    EXPECT_EQ(mated.best_move, MOVE_NONE);
    EXPECT_EQ(mated.score, -MATE);
    const auto stalemate = search("7k/5Q2/6K1/8/8/8/8/8 b - - 0 1", depth(3));
    EXPECT_EQ(stalemate.best_move, MOVE_NONE);
    EXPECT_EQ(stalemate.score, DRAW);
}

TEST(Search, SingleLegalMoveStopsAfterDepthOneOnTheClock) {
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

TEST(Search, DrawsByHistoryAreSeen) {
    // Black is a queen up, but the fifty-move rule ends the game after any quiet move.
    const auto fifty = search("7k/8/8/8/8/1q6/8/K7 w - - 99 80", depth(3));
    EXPECT_EQ(fifty.score, DRAW);
}
