/**
 * @file selfplay.hpp
 * @brief Self-play games that produce training data for the neural network evaluation.
 *
 * A game depends only on the seed, its number and the node limit, and games are written in order of
 * their numbers. The same settings therefore give the same files with any number of threads.
 */
#pragma once

#include <cstdint>
#include <optional>
#include <ostream>
#include <string>
#include <vector>

#include "search/searcher.hpp"

namespace ce::datagen
{

// The last game of every group of this size is held out, to notice overfitting in training.
inline constexpr std::int64_t HELD_OUT_INTERVAL = 20;

struct Sample
{
    std::string fen;
    int score;  // centipawns, from White's point of view
};

struct Game
{
    std::vector<Sample> samples;
    int result = 0;  // 1 when White wins, 0 for a draw, -1 when Black wins

    int rejected_openings = 0;
    // Every position searched after the opening is a sample or counted in one of these.
    int in_check = 0;
    int tactical = 0;  // the best move is a capture or a promotion
    int mate_scores = 0;
};

struct Settings
{
    std::uint64_t seed = 1;
    std::int64_t first_game = 0;
    std::int64_t games = 1;
    std::int64_t nodes = 5000;  // for each move
    int threads = 1;
    // No new game starts after this time. What is written is then the start of the full output.
    std::optional<double> seconds;
};

struct Summary
{
    std::int64_t games = 0;
    std::int64_t white_wins = 0;
    std::int64_t draws = 0;
    std::int64_t black_wins = 0;
    std::int64_t rejected_openings = 0;
    std::int64_t training_positions = 0;
    std::int64_t held_out_positions = 0;
    std::int64_t in_check = 0;
    std::int64_t tactical = 0;
    std::int64_t mate_scores = 0;
    double seconds = 0;
};

// Clears the searcher first, so that earlier games have no influence.
Game play_game(Searcher& searcher, std::uint64_t seed, std::int64_t number, std::int64_t nodes);

// One line per position: `<FEN> | <score> | <result>`, with the result as 1.0, 0.5 or 0.0.
std::string to_text(const Game& game);

// Throws std::runtime_error when the output cannot be written.
Summary generate(const Settings& settings, std::ostream& training, std::ostream& held_out);

}  // namespace ce::datagen
