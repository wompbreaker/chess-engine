/**
 * @file main.cpp
 * @brief The `datagen` program: options, output files and a summary in JSON.
 */

#include <cstdio>
#include <exception>
#include <fstream>
#include <iostream>
#include <limits>
#include <optional>
#include <string>
#include <string_view>
#include <vector>

#include "datagen/selfplay.hpp"
#include "text.hpp"

namespace
{

constexpr const char* USAGE =
    "usage: datagen --out <prefix> --games <n> [options]\n"
    "\n"
    "Writes <prefix>.train.txt and <prefix>.held-out.txt, and a summary in JSON to stdout.\n"
    "\n"
    "  --seed <n>        seed of the random openings (1)\n"
    "  --first-game <n>  number of the first game (0); give every machine its own range\n"
    "  --nodes <n>       nodes for each move (5000)\n"
    "  --threads <n>     games played at once (1)\n"
    "  --minutes <n>     start no new game after this time\n";

struct Options
{
    ce::datagen::Settings settings;
    std::string prefix;
};

std::optional<Options> parse(const std::vector<std::string>& args)
{
    Options options;
    bool has_games = false;
    if (args.size() % 2 != 0)
    {
        return std::nullopt;
    }
    for (std::size_t index = 0; index < args.size(); index += 2)
    {
        const std::string& name = args[index];
        const std::string& value = args[index + 1];
        if (name == "--out")
        {
            options.prefix = value;
            continue;
        }
        const auto number = ce::text::parse_int(value);
        const std::int64_t least = name == "--seed" || name == "--first-game" ? 0 : 1;
        if (!number || *number < least || *number > std::numeric_limits<std::int32_t>::max())
        {
            return std::nullopt;
        }
        if (name == "--seed")
        {
            options.settings.seed = static_cast<std::uint64_t>(*number);
        }
        else if (name == "--first-game")
        {
            options.settings.first_game = *number;
        }
        else if (name == "--games")
        {
            options.settings.games = *number;
            has_games = true;
        }
        else if (name == "--nodes")
        {
            options.settings.nodes = *number;
        }
        else if (name == "--threads")
        {
            options.settings.threads = static_cast<int>(*number);
        }
        else if (name == "--minutes")
        {
            options.settings.seconds = static_cast<double>(*number) * 60;
        }
        else
        {
            return std::nullopt;
        }
    }
    if (options.prefix.empty() || !has_games)
    {
        return std::nullopt;
    }
    return options;
}

void print_summary(const ce::datagen::Settings& settings, const ce::datagen::Summary& summary)
{
    std::cout << "{\"seed\": " << settings.seed << ", \"first_game\": " << settings.first_game
              << ", \"nodes\": " << settings.nodes << ", \"games\": " << summary.games
              << ", \"white_wins\": " << summary.white_wins << ", \"draws\": " << summary.draws
              << ", \"black_wins\": " << summary.black_wins
              << ", \"rejected_openings\": " << summary.rejected_openings
              << ", \"training_positions\": " << summary.training_positions
              << ", \"held_out_positions\": " << summary.held_out_positions
              << ", \"skipped_in_check\": " << summary.in_check
              << ", \"skipped_tactical\": " << summary.tactical
              << ", \"skipped_mate_scores\": " << summary.mate_scores
              << ", \"threads\": " << settings.threads << ", \"seconds\": " << summary.seconds
              << "}\n";
}

}  // namespace

int main(int argc, char** argv)
{
    const auto options = parse({argv + 1, argv + argc});
    if (!options)
    {
        std::fputs(USAGE, stderr);
        return 2;
    }
    try
    {
        // Binary, so that lines end the same way on every system.
        std::ofstream training(options->prefix + ".train.txt", std::ios::binary);
        std::ofstream held_out(options->prefix + ".held-out.txt", std::ios::binary);
        if (!training || !held_out)
        {
            std::fprintf(stderr, "cannot create %s.*.txt\n", options->prefix.c_str());
            return 1;
        }
        print_summary(options->settings,
                      ce::datagen::generate(options->settings, training, held_out));
    }
    catch (const std::exception& error)
    {
        std::fprintf(stderr, "%s\n", error.what());
        return 1;
    }
    return 0;
}
