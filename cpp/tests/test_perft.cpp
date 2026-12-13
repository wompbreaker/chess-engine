#include <gtest/gtest.h>

#include <fstream>
#include <sstream>
#include <string>
#include <vector>

#include "core/perft.hpp"

using namespace ce;

namespace {

struct PerftCase {
    std::string fen;
    int depth;
    std::uint64_t nodes;
};

// Every (fen, depth) pair from the repository's perft EPD files, up to a node budget so
// the suite stays fast. `make parity` and the Python suite cover the deeper counts.
std::vector<PerftCase> load_cases(const std::string& name, std::uint64_t max_nodes) {
    std::ifstream file(std::string(CE_DATA_DIR) + "/" + name);
    std::vector<PerftCase> cases;
    std::string line;
    while (std::getline(file, line)) {
        line = line.substr(0, line.find('#'));
        const auto first = line.find(';');
        if (first == std::string::npos) continue;
        const std::string fen = line.substr(0, first);
        std::stringstream fields(line.substr(first));
        std::string field;
        while (std::getline(fields, field, ';')) {
            std::stringstream entry(field);
            std::string depth;
            std::uint64_t nodes;
            if (entry >> depth >> nodes && depth.size() > 1 && depth[0] == 'D' &&
                nodes <= max_nodes) {
                cases.push_back({fen, std::stoi(depth.substr(1)), nodes});
            }
        }
    }
    return cases;
}

void check(const std::vector<PerftCase>& cases) {
    ASSERT_FALSE(cases.empty());
    for (const auto& c : cases) {
        Position pos(c.fen);
        EXPECT_EQ(perft(pos, c.depth), c.nodes) << c.fen << " depth " << c.depth;
        EXPECT_EQ(pos.fen(), Position(c.fen).fen());
    }
}

}  // namespace

TEST(Perft, StandardPositions) { check(load_cases("perft_standard.epd", 5'000'000)); }

TEST(Perft, EdgeCases) { check(load_cases("perft_edge_cases.epd", 5'000'000)); }

TEST(Perft, DivideSumsToPerftAndSortsByMove) {
    Position pos;
    const auto counts = divide(pos, 3);
    std::uint64_t total = 0;
    for (const auto& [uci, count] : counts) total += count;
    EXPECT_EQ(counts.size(), 20u);
    EXPECT_EQ(counts.begin()->first, "a2a3");
    EXPECT_EQ(total, 8902u);
}
