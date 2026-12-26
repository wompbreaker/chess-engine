/**
 * @file test_eval.cpp
 * @brief Tests of the classical evaluation.
 */

#include <gtest/gtest.h>

#include <cctype>
#include <random>
#include <sstream>

#include "eval/classical.hpp"
#include "movegen.hpp"

using namespace ce;

namespace
{

char swap_case(char c)
{
    const auto letter = static_cast<unsigned char>(c);
    return static_cast<char>(std::isupper(letter) ? std::tolower(letter) : std::toupper(letter));
}

// The same position with colours swapped and the board flipped vertically.
std::string mirror(const std::string& fen)
{
    std::stringstream fields(fen);
    std::string placement;
    std::string side;
    std::string castling;
    std::string ep;
    std::string halfmove;
    std::string fullmove;
    fields >> placement >> side >> castling >> ep >> halfmove >> fullmove;
    std::vector<std::string> ranks;
    std::stringstream rows(placement);
    for (std::string row; std::getline(rows, row, '/');)
    {
        ranks.insert(ranks.begin(), row);
    }
    std::string flipped;
    for (std::size_t i = 0; i < ranks.size(); ++i)
    {
        for (char& c : ranks[i])
        {
            c = swap_case(c);
        }
        flipped += (i ? "/" : "") + ranks[i];
    }
    std::string rights;
    for (const char c : std::string("kqKQ"))
    {
        if (castling.find(c) != std::string::npos)
        {
            rights += swap_case(c);
        }
    }
    if (ep != "-")
    {
        ep[1] = ep[1] == '3' ? '6' : '3';
    }
    return flipped + (side == "w" ? " b " : " w ") + (rights.empty() ? "-" : rights) + " " + ep +
           " " + halfmove + " " + fullmove;
}

}  // namespace

// Every weight pair fits in one integer, so the halves must not leak into each other.
TEST(Eval, PackedScoreKeepsItsHalvesApart)
{
    const int values[] = {-100'000, -961, -1, 0, 1, 14, 960, 100'000};
    for (const int mg : values)
    {
        for (const int eg : values)
        {
            const Score score(mg, eg);
            EXPECT_EQ(score.mg(), mg);
            EXPECT_EQ(score.eg(), eg);
            const Score sum = score + Score(-7, 3);
            EXPECT_EQ(sum.mg(), mg - 7);
            EXPECT_EQ(sum.eg(), eg + 3);
            const Score difference = Score(5, -2) - score;
            EXPECT_EQ(difference.mg(), 5 - mg);
            EXPECT_EQ(difference.eg(), -2 - eg);
        }
    }
}

TEST(Eval, ReferenceScores)
{
    ClassicalEvaluator evaluator;
    const std::pair<const char*, int> cases[] = {
        {STARTING_FEN, 14},
        {"r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1", 71},
        {"8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1", -35},
        {"r4rk1/1pp1qppp/p1np1n2/2b1p1B1/2B1P1b1/P1NP1N2/1PP1QPPP/R4RK1 w - - 0 10", 14},
        {"4k3/8/8/8/8/8/8/4KN2 w - - 0 1", 0},  // insufficient material
        {"r1bqk2r/ppp2ppp/2n2n2/3pp3/1bPP4/2N1PN2/PP3PPP/R1BQKB1R w KQkq - 0 6", -9},
    };
    for (const auto& [fen, score] : cases)
    {
        EXPECT_EQ(evaluator.evaluate(Position(fen)), score) << fen;
    }
}

TEST(Eval, ColourMirrorScoresIdentically)
{
    ClassicalEvaluator evaluator;
    std::mt19937 rng(7);
    for (int game = 0; game < 40; ++game)
    {
        Position pos;
        for (int ply = 0; ply < 80; ++ply)
        {
            const auto moves = generate_legal(pos);
            if (moves.empty())
            {
                break;
            }
            pos.make_move(moves[rng() % moves.size()]);
            const Position mirrored(mirror(pos.fen()));
            ASSERT_EQ(evaluator.evaluate(pos), evaluator.evaluate(mirrored)) << pos.fen();
        }
    }
}
