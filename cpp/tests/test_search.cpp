#include <gtest/gtest.h>

#include <chrono>

#include "core/eval/classical.hpp"
#include "core/search/searcher.hpp"
#include "core/version.hpp"

using namespace ce;

namespace {

std::unique_ptr<Searcher> make(const VersionTraits& traits, Evaluator& evaluator) {
    if (traits.brain == Brain::SearchV5) return std::make_unique<SearcherV5>(evaluator);
    return std::make_unique<SearcherV6>(evaluator, 16, traits.searcher_v6_config());
}

SearchResult search(const VersionTraits& traits, const std::string& fen, SearchLimits limits) {
    ClassicalEvaluator evaluator;
    auto searcher = make(traits, evaluator);
    Position pos(fen);
    return searcher->search(pos, limits, {}, SearchSignals{});
}

SearchLimits depth(int d) {
    SearchLimits limits;
    limits.depth = d;
    return limits;
}

}  // namespace

// Node counts and best moves recorded from each version's own Python tag.
TEST(Search, DepthThreeMatchesPythonPerVersion) {
    struct Expected {
        const char* move;
        std::uint64_t nodes;
    };
    const char* fens[] = {
        STARTING_FEN,
        "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1",
        "8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1",
        "r4rk1/1pp1qppp/p1np1n2/2b1p1B1/2B1P1b1/P1NP1N2/1PP1QPPP/R4RK1 w - - 0 10",
    };
    const Expected v5[] = {{"b1c3", 737}, {"e2a6", 41766}, {"b4f4", 481}, {"c3d5", 8564}};
    const Expected v6[] = {{"b1c3", 543}, {"e2a6", 14717}, {"b4f4", 500}, {"c3d5", 1518}};
    for (const auto& traits : VERSIONS) {
        if (traits.brain != Brain::SearchV5 && traits.brain != Brain::SearchV6) continue;
        const Expected* expected = traits.brain == Brain::SearchV5 ? v5 : v6;
        for (int i = 0; i < 4; ++i) {
            const auto result = search(traits, fens[i], depth(3));
            EXPECT_EQ(move_to_uci(result.best_move), expected[i].move)
                << traits.tag << " " << fens[i];
            EXPECT_EQ(result.nodes, expected[i].nodes) << traits.tag << " " << fens[i];
        }
    }
}

TEST(Search, FindsMateInOne) {
    // Scholar's-mate pattern: Qxf7# is mate in one, so the search must report mate 1.
    const auto result =
        search(*find_version("v8.1"),
               "r1bqkb1r/pppp1ppp/2n2n2/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR w KQkq - 4 4", depth(4));
    EXPECT_EQ(move_to_uci(result.best_move), "h5f7");
    EXPECT_TRUE(is_mate_score(result.score));
    EXPECT_EQ(mate_distance_in_moves(result.score), 1);
}

TEST(Search, NodeLimitIsExactAndPositionIsRestored) {
    for (const char* tag : {"v5", "v6", "v8.1"}) {
        ClassicalEvaluator evaluator;
        auto searcher = make(*find_version(tag), evaluator);
        Position pos("r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1");
        const std::string before = pos.fen();
        SearchLimits limits;
        limits.nodes = 1000;
        const auto result = searcher->search(pos, limits, {}, SearchSignals{});
        EXPECT_EQ(result.nodes, 1000u) << tag;
        EXPECT_NE(result.best_move, MOVE_NONE) << tag;
        EXPECT_EQ(pos.fen(), before) << tag;
        EXPECT_TRUE(pos.history().empty()) << tag;
    }
}

TEST(Search, StopSignalSetBeforeStartStillStops) {
    SearchSignals signals;
    signals.stop->set();
    ClassicalEvaluator evaluator;
    SearcherV6 searcher(evaluator, 16, find_version("v8.1")->searcher_v6_config());
    Position pos;
    SearchLimits limits;
    limits.infinite = true;
    const auto result = searcher.search(pos, limits, {}, signals);
    EXPECT_EQ(result.depth, 0);
    EXPECT_NE(result.best_move, MOVE_NONE);
}

TEST(Search, NoLegalMovesReportsMateOrStalemate) {
    const auto mated = search(*find_version("v8.1"), "7k/6Q1/6K1/8/8/8/8/8 b - - 0 1", depth(3));
    EXPECT_EQ(mated.best_move, MOVE_NONE);
    EXPECT_EQ(mated.score, -MATE);
    const auto stalemate = search(*find_version("v5"), "7k/5Q2/6K1/8/8/8/8/8 b - - 0 1", depth(3));
    EXPECT_EQ(stalemate.best_move, MOVE_NONE);
    EXPECT_EQ(stalemate.score, DRAW);
}

TEST(Search, SingleLegalMoveStopsAfterDepthOneOnTheClock) {
    // White is in check from the rook and Kg2 is the only legal move.
    const std::string fen = "7k/8/8/8/8/8/7P/r6K w - - 0 1";
    for (const char* tag : {"v5", "v6", "v8.1"}) {
        SearchLimits timed;
        timed.wtime = timed.btime = 600'000;
        const auto start = std::chrono::steady_clock::now();
        const auto quick = search(*find_version(tag), fen, timed);
        EXPECT_LT(std::chrono::steady_clock::now() - start, std::chrono::seconds(1)) << tag;
        EXPECT_EQ(quick.depth, 1) << tag;
        EXPECT_EQ(move_to_uci(quick.best_move), "h1g2") << tag;

        // An explicit depth is still searched in full.
        EXPECT_EQ(search(*find_version(tag), fen, depth(4)).depth, 4) << tag;
    }
}
