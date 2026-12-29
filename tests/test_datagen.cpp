/**
 * @file test_datagen.cpp
 * @brief Tests of the self-play games and the training data they produce.
 */

#include <gtest/gtest.h>

#include <algorithm>
#include <cstdlib>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>

#include "datagen/selfplay.hpp"
#include "eval/classical.hpp"
#include "text.hpp"

using namespace ce;
using namespace ce::datagen;

namespace
{

struct Output
{
    std::string training;
    std::string held_out;
    Summary summary;
};

Settings settings(std::int64_t first_game, std::int64_t games, int threads = 1)
{
    Settings result;
    result.seed = 7;
    result.first_game = first_game;
    result.games = games;
    result.nodes = 100;
    result.threads = threads;
    return result;
}

Output run(const Settings& settings)
{
    std::ostringstream training;
    std::ostringstream held_out;
    const Summary summary = generate(settings, training, held_out);
    return {training.str(), held_out.str(), summary};
}

Game play(std::int64_t number, std::uint64_t seed = 7)
{
    ClassicalEvaluator evaluator;
    Searcher searcher(evaluator, 16);
    return play_game(searcher, seed, number, 100);
}

std::int64_t line_count(const std::string& text)
{
    return std::count(text.begin(), text.end(), '\n');
}

}  // namespace

TEST(Datagen, OutputDoesNotDependOnThreads)
{
    const Output one = run(settings(0, 24, 1));
    const Output three = run(settings(0, 24, 3));
    EXPECT_EQ(one.training, three.training);
    EXPECT_EQ(one.held_out, three.held_out);
}

TEST(Datagen, RangesOfGamesAddUp)
{
    const Output all = run(settings(15, 10));
    const Output first = run(settings(15, 3));
    const Output second = run(settings(18, 7));
    EXPECT_EQ(all.training, first.training + second.training);
    EXPECT_EQ(all.held_out, first.held_out + second.held_out);
}

TEST(Datagen, HoldsOutWholeGames)
{
    const Output output = run(settings(18, 3));
    EXPECT_EQ(output.training, to_text(play(18)) + to_text(play(20)));
    EXPECT_EQ(output.held_out, to_text(play(19)));
}

TEST(Datagen, SeedAndNumberChangeTheGame)
{
    EXPECT_NE(to_text(play(0)), to_text(play(1)));
    EXPECT_NE(to_text(play(0)), to_text(play(0, 8)));
}

TEST(Datagen, WritesQuietPositionsWithTheResult)
{
    const Output output = run(settings(0, 20, 3));
    std::istringstream lines(output.training + output.held_out);
    std::string line;
    while (std::getline(lines, line))
    {
        const auto fields = text::split(line);
        ASSERT_EQ(fields.size(), 10u) << line;  // six of the FEN, two bars, score and result
        EXPECT_EQ(fields[6], "|") << line;
        EXPECT_EQ(fields[8], "|") << line;
        const std::string fen = line.substr(0, line.find(" | "));
        const Position pos(fen);
        EXPECT_EQ(pos.fen(), fen);
        EXPECT_FALSE(pos.in_check()) << line;
        const auto score = text::parse_int(fields[7]);
        ASSERT_TRUE(score) << line;
        EXPECT_FALSE(is_mate_score(static_cast<int>(*score))) << line;
        EXPECT_TRUE(fields[9] == "1.0" || fields[9] == "0.5" || fields[9] == "0.0") << line;
    }
}

TEST(Datagen, ScoresAndResultsAreFromWhitesPointOfView)
{
    // One side ends far ahead in most decided games, whichever side has the last move.
    int checked = 0;
    for (std::int64_t number = 0; number < 20; ++number)
    {
        const Game game = play(number);
        if (game.result == 0 || game.samples.empty() || std::abs(game.samples.back().score) < 1000)
        {
            continue;
        }
        EXPECT_EQ(game.samples.back().score > 0, game.result > 0) << number;
        ++checked;
    }
    EXPECT_GT(checked, 5);
}

TEST(Datagen, SummaryMatchesTheOutput)
{
    const Output output = run(settings(0, 20, 2));
    const Summary& summary = output.summary;
    EXPECT_EQ(summary.games, 20);
    EXPECT_EQ(summary.white_wins + summary.draws + summary.black_wins, 20);
    EXPECT_EQ(summary.training_positions, line_count(output.training));
    EXPECT_EQ(summary.held_out_positions, line_count(output.held_out));
}

TEST(Datagen, StopsStartingGamesWhenTheTimeIsUp)
{
    Settings limited = settings(0, 1000);
    limited.seconds = 0;
    EXPECT_EQ(run(limited).summary.games, 0);
}

TEST(Datagen, ReportsOutputThatCannotBeWritten)
{
    std::ostringstream training;
    std::ostringstream held_out;
    training.setstate(std::ios::badbit);
    EXPECT_THROW(generate(settings(0, 1), training, held_out), std::runtime_error);
}
