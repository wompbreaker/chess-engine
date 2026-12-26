/**
 * @file test_perft.cpp
 * @brief Move generation checked against known perft counts.
 */

#include <gtest/gtest.h>

#include <fstream>
#include <future>
#include <limits>
#include <sstream>
#include <string>
#include <vector>

#include "perft.hpp"

using namespace ce;

namespace
{

struct PerftCase
{
    std::string fen;
    int depth;
    std::uint64_t nodes;
};

// Every (fen, depth) pair from the repository's perft EPD files, up to a node budget so
// the suite stays fast.
std::vector<PerftCase> load_cases(const std::string& name, std::uint64_t max_nodes)
{
    std::ifstream file(std::string(CE_DATA_DIR) + "/" + name);
    std::vector<PerftCase> cases;
    std::string line;
    while (std::getline(file, line))
    {
        line = line.substr(0, line.find('#'));
        const auto first = line.find(';');
        if (first == std::string::npos)
        {
            continue;
        }
        const std::string fen = line.substr(0, first);
        std::stringstream fields(line.substr(first));
        std::string field;
        while (std::getline(fields, field, ';'))
        {
            std::stringstream entry(field);
            std::string depth;
            std::uint64_t nodes;
            if (entry >> depth >> nodes && depth.size() > 1 && depth[0] == 'D' &&
                nodes <= max_nodes)
            {
                cases.push_back({fen, std::stoi(depth.substr(1)), nodes});
            }
        }
    }
    return cases;
}

void check(const std::vector<PerftCase>& cases)
{
    ASSERT_FALSE(cases.empty());
    for (const auto& c : cases)
    {
        Position pos(c.fen);
        EXPECT_EQ(perft(pos, c.depth), c.nodes) << c.fen << " depth " << c.depth;
        EXPECT_EQ(pos.fen(), Position(c.fen).fen());
    }
}

}  // namespace

TEST(Perft, StandardPositions) { check(load_cases("perft_standard.epd", 5'000'000)); }

TEST(Perft, EdgeCases) { check(load_cases("perft_edge_cases.epd", 5'000'000)); }

// Billions of nodes, counted in parallel. Only `make perft-deep` runs this one, which is also
// what the deep perft workflow calls.
TEST(Perft, DISABLED_Deep)
{
    const auto cases = load_cases("perft_deep.epd", std::numeric_limits<std::uint64_t>::max());
    ASSERT_FALSE(cases.empty());
    std::vector<std::future<std::uint64_t>> counts;
    for (const auto& c : cases)
    {
        counts.push_back(std::async(std::launch::async,
                                    [&c]
                                    {
                                        Position pos(c.fen);
                                        return perft(pos, c.depth);
                                    }));
    }
    for (std::size_t i = 0; i < cases.size(); ++i)
    {
        EXPECT_EQ(counts[i].get(), cases[i].nodes) << cases[i].fen << " depth " << cases[i].depth;
    }
}

TEST(Perft, DivideSumsToPerftAndSortsByMove)
{
    Position pos;
    const auto counts = divide(pos, 3);
    std::uint64_t total = 0;
    for (const auto& [uci, count] : counts)
    {
        total += count;
    }
    EXPECT_EQ(counts.size(), 20u);
    EXPECT_EQ(counts.begin()->first, "a2a3");
    EXPECT_EQ(total, 8902u);
}
