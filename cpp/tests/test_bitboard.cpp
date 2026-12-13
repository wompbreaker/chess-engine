#include <gtest/gtest.h>

#include "core/bitboard.hpp"

using namespace ce;

TEST(Bitboard, RayScanStopsAtFirstBlocker) {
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

TEST(Bitboard, BetweenIsExclusiveAndEmptyWhenUnaligned) {
    EXPECT_EQ(TABLES.between[4][7], square_bb(5) | square_bb(6));  // e1-h1
    EXPECT_EQ(TABLES.between[0][63], 0x0040201008040200ULL);       // a1-h8 diagonal
    EXPECT_EQ(TABLES.between[0][10], 0u);                          // a1-c2: not aligned
}

TEST(Bitboard, LeaperTablesDoNotWrap) {
    EXPECT_EQ(popcount(TABLES.knight[0]), 2);
    EXPECT_EQ(popcount(TABLES.knight[7]), 2);
    EXPECT_EQ(popcount(TABLES.king[63]), 3);
    EXPECT_EQ(TABLES.pawn[WHITE][8], square_bb(17));  // a2 attacks only b3
    EXPECT_EQ(TABLES.pawn[BLACK][15], square_bb(6));  // h2 attacks only g1
}
