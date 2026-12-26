/**
 * @file test_bitboard.cpp
 * @brief Tests of slider attacks and the geometry tables.
 */

#include <gtest/gtest.h>

#include <random>

#include "bitboard.hpp"

using namespace ce;

TEST(Bitboard, SlidersStopAtFirstBlocker)
{
    // Rook on d4 with blockers on d6 and f4: the blockers themselves are attacked.
    const Bitboard occupied = square_bb(43) | square_bb(29);
    const Bitboard attacks = rook_attacks(27, occupied);
    EXPECT_TRUE(attacks & square_bb(43));
    EXPECT_FALSE(attacks & square_bb(51));
    EXPECT_TRUE(attacks & square_bb(29));
    EXPECT_FALSE(attacks & square_bb(30));
    EXPECT_EQ(popcount(rook_attacks(0, 0)), 14);
    EXPECT_EQ(popcount(bishop_attacks(27, 0)), 13);
}

// The ray scan is the oracle. Random boards also put pieces off the slider's lines and on the
// edges, which the lookup has to ignore.
TEST(Bitboard, MagicLookupMatchesRayScan)
{
    std::mt19937_64 random(49);
    for (Square square = 0; square < SQUARE_NB; ++square)
    {
        for (int i = 0; i < 20'000; ++i)
        {
            Bitboard occupied = random();
            for (int thin = i % 4; thin > 0; --thin)
            {
                occupied &= random();  // full to sparse
            }
            ASSERT_EQ(rook_attacks(square, occupied), ray_scan::rook_attacks(square, occupied))
                << "rook on " << square_name(square) << ", occupied " << occupied;
            ASSERT_EQ(bishop_attacks(square, occupied), ray_scan::bishop_attacks(square, occupied))
                << "bishop on " << square_name(square) << ", occupied " << occupied;
        }
    }
}

// Every blocker set a slider can meet, so no table entry goes unchecked.
TEST(Bitboard, MagicLookupIsRightForEveryBlockerSet)
{
    for (Square square = 0; square < SQUARE_NB; ++square)
    {
        const auto check = [&](const Magic& magic, auto scan)
        {
            Bitboard blockers = 0;
            do
            {
                ASSERT_EQ(magic.lookup(blockers), scan(square, blockers))
                    << square_name(square) << ", blockers " << blockers;
                blockers = (blockers - magic.mask) & magic.mask;
            } while (blockers);
        };
        check(MAGICS.rook[square], ray_scan::rook_attacks);
        check(MAGICS.bishop[square], ray_scan::bishop_attacks);
    }
}

TEST(Bitboard, BetweenIsExclusiveAndEmptyWhenUnaligned)
{
    EXPECT_EQ(TABLES.between[4][7], square_bb(5) | square_bb(6));  // e1-h1
    EXPECT_EQ(TABLES.between[0][63], 0x0040201008040200ULL);       // a1-h8 diagonal
    EXPECT_EQ(TABLES.between[0][10], 0u);                          // a1-c2: not aligned
}

TEST(Bitboard, LeaperTablesDoNotWrap)
{
    EXPECT_EQ(popcount(TABLES.knight[0]), 2);
    EXPECT_EQ(popcount(TABLES.knight[7]), 2);
    EXPECT_EQ(popcount(TABLES.king[63]), 3);
    EXPECT_EQ(TABLES.pawn[WHITE][8], square_bb(17));  // a2 attacks only b3
    EXPECT_EQ(TABLES.pawn[BLACK][15], square_bb(6));  // h2 attacks only g1
}
