/**
 * @file selfplay.cpp
 * @brief Random openings, self-play with a node limit, and the choice of positions to keep.
 */

#include "datagen/selfplay.hpp"

#include <algorithm>
#include <chrono>
#include <cstdlib>
#include <map>
#include <mutex>
#include <random>
#include <stdexcept>
#include <thread>
#include <utility>

#include "eval/classical.hpp"
#include "movegen.hpp"

namespace ce::datagen
{

namespace
{

constexpr int HASH_MB = 16;

// An opening has this many random plies or one more, so that either side can be the first to think.
constexpr int OPENING_PLIES = 8;
// Openings with a larger score for either side are replaced.
constexpr int OPENING_SCORE_MAX = 400;

// A game is won once both sides have agreed on at least this score for this many plies in a row.
constexpr int WIN_SCORE = 2000;
constexpr int WIN_PLIES = 4;
// Longer games are drawn.
constexpr int GAME_PLIES_MAX = 400;
constexpr int FIFTY_MOVES = 100;  // in plies

std::mt19937_64 random_for(std::uint64_t seed, std::int64_t number)
{
    const auto low = [](std::uint64_t value) { return static_cast<std::uint32_t>(value); };
    const auto high = [](std::uint64_t value) { return static_cast<std::uint32_t>(value >> 32); };
    const auto game = static_cast<std::uint64_t>(number);
    std::seed_seq sequence{low(seed), high(seed), low(game), high(game)};
    return std::mt19937_64(sequence);
}

// The standard distributions differ between libraries. The bias of the remainder is negligible.
std::size_t random_below(std::mt19937_64& random, std::size_t limit)
{
    return static_cast<std::size_t>(random() % limit);
}

// Random legal moves from the starting position, to a position that still has a legal move.
Position random_opening(std::mt19937_64& random)
{
    while (true)
    {
        Position pos;
        const std::size_t plies = OPENING_PLIES + random_below(random, 2);
        std::vector<Move> moves = generate_legal(pos);
        for (std::size_t ply = 0; ply < plies && !moves.empty(); ++ply)
        {
            pos.make_move(moves[random_below(random, moves.size())]);
            moves = generate_legal(pos);
        }
        if (!moves.empty())
        {
            return pos;
        }
    }
}

// The search already avoids a single repetition, but a game is only drawn by the third occurrence.
bool is_threefold_repetition(const Position& pos)
{
    const auto& history = pos.history();
    const auto length = static_cast<std::int64_t>(history.size());
    const std::int64_t oldest = std::max<std::int64_t>(0, length - pos.halfmove_clock());
    int earlier = 0;
    for (std::int64_t index = length - 2; index >= oldest; index -= 2)
    {
        earlier += history[static_cast<std::size_t>(index)].key == pos.key() ? 1 : 0;
    }
    return earlier >= 2;
}

int sign(int value) { return (value > 0) - (value < 0); }

// The result by the rules, from White's point of view, or nullopt when the game goes on.
std::optional<int> result_by_rule(Position& pos)
{
    if (generate_legal(pos).empty())
    {
        if (!pos.in_check())
        {
            return 0;
        }
        return pos.side_to_move() == WHITE ? -1 : 1;
    }
    if (pos.halfmove_clock() >= FIFTY_MOVES || is_insufficient_material(pos) ||
        is_threefold_repetition(pos))
    {
        return 0;
    }
    return std::nullopt;
}

void add(Summary& summary, const Game& game, bool held_out)
{
    ++summary.games;
    summary.white_wins += game.result > 0 ? 1 : 0;
    summary.draws += game.result == 0 ? 1 : 0;
    summary.black_wins += game.result < 0 ? 1 : 0;
    summary.rejected_openings += game.rejected_openings;
    (held_out ? summary.held_out_positions : summary.training_positions) +=
        static_cast<std::int64_t>(game.samples.size());
    summary.in_check += game.in_check;
    summary.tactical += game.tactical;
    summary.mate_scores += game.mate_scores;
}

}  // namespace

Game play_game(Searcher& searcher, std::uint64_t seed, std::int64_t number, std::int64_t nodes)
{
    std::mt19937_64 random = random_for(seed, number);
    searcher.new_game();
    SearchLimits limits;
    limits.nodes = nodes;
    const auto think = [&](Position& pos)
    { return searcher.search(pos, limits, {}, SearchSignals{}); };

    Game game;
    Position pos = random_opening(random);
    SearchResult found = think(pos);
    while (std::abs(found.score) > OPENING_SCORE_MAX)
    {
        ++game.rejected_openings;
        pos = random_opening(random);
        found = think(pos);
    }

    int winner = 0;  // the side that the last scores call winning, as in Game::result
    int winning_plies = 0;
    for (int ply = 1;; ++ply)
    {
        const int score = pos.side_to_move() == WHITE ? found.score : -found.score;
        if (is_mate_score(score))
        {
            ++game.mate_scores;
            game.result = sign(score);
            return game;
        }
        if (pos.in_check())
        {
            ++game.in_check;
        }
        else if (move_flags(found.best_move) & (CAPTURE_BIT | PROMOTION_BIT))
        {
            ++game.tactical;
        }
        else
        {
            game.samples.push_back({pos.fen(), score});
        }

        const int leader = std::abs(score) >= WIN_SCORE ? sign(score) : 0;
        winning_plies = leader == winner ? winning_plies + 1 : 1;
        winner = leader;
        if (winner != 0 && winning_plies >= WIN_PLIES)
        {
            game.result = winner;
            return game;
        }

        pos.make_move(found.best_move);
        if (const auto result = result_by_rule(pos))
        {
            game.result = *result;
            return game;
        }
        if (ply >= GAME_PLIES_MAX)
        {
            return game;
        }
        found = think(pos);
    }
}

std::string to_text(const Game& game)
{
    const char* const result = game.result > 0 ? "1.0" : game.result < 0 ? "0.0" : "0.5";
    std::string text;
    for (const Sample& sample : game.samples)
    {
        text += sample.fen + " | " + std::to_string(sample.score) + " | " + result + '\n';
    }
    return text;
}

Summary generate(const Settings& settings, std::ostream& training, std::ostream& held_out)
{
    const auto start = std::chrono::steady_clock::now();
    const auto elapsed = [&]
    { return std::chrono::duration<double>(std::chrono::steady_clock::now() - start).count(); };

    std::mutex mutex;  // guards everything below
    Summary summary;
    std::int64_t next_to_play = 0;
    std::int64_t next_to_write = 0;
    std::map<std::int64_t, Game> finished;  // games that wait for an earlier one
    bool failed = false;

    const auto next_game = [&]() -> std::optional<std::int64_t>
    {
        std::lock_guard lock(mutex);
        const bool out_of_time = settings.seconds && elapsed() >= *settings.seconds;
        if (failed || out_of_time || next_to_play >= settings.games)
        {
            return std::nullopt;
        }
        return next_to_play++;
    };
    const auto finish = [&](std::int64_t index, Game game)
    {
        std::lock_guard lock(mutex);
        finished.emplace(index, std::move(game));
        for (auto it = finished.begin(); it != finished.end() && it->first == next_to_write;
             it = finished.erase(it))
        {
            const std::int64_t number = settings.first_game + next_to_write++;
            const bool is_held_out = number % HELD_OUT_INTERVAL == HELD_OUT_INTERVAL - 1;
            std::ostream& out = is_held_out ? held_out : training;
            out << to_text(it->second);
            failed = failed || !out;
            add(summary, it->second, is_held_out);
        }
    };
    const auto work = [&]
    {
        ClassicalEvaluator evaluator;
        Searcher searcher(evaluator, HASH_MB);
        while (const auto index = next_game())
        {
            finish(*index, play_game(searcher, settings.seed, settings.first_game + *index,
                                     settings.nodes));
        }
    };

    std::vector<std::thread> threads;
    for (int count = 0; count < settings.threads; ++count)
    {
        threads.emplace_back(work);
    }
    for (std::thread& thread : threads)
    {
        thread.join();
    }
    training.flush();
    held_out.flush();
    if (failed || !training || !held_out)
    {
        throw std::runtime_error("cannot write the output");
    }
    summary.seconds = elapsed();
    return summary;
}

}  // namespace ce::datagen
