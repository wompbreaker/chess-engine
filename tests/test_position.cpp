/**
 * @file test_position.cpp
 * @brief Tests of FEN handling, make/unmake and position keys.
 */

#include <gtest/gtest.h>

#include <random>
#include <utility>

#include "movegen.hpp"
#include "position.hpp"

using namespace ce;

TEST(Position, FenRoundTrips)
{
    for (const char* fen : {
             STARTING_FEN,
             "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1",
             "8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1",
             "rnbqkbnr/ppp1p1pp/8/3pPp2/8/8/PPPP1PPP/RNBQKBNR w KQkq f6 0 3",
         })
    {
        EXPECT_EQ(Position(fen).fen(), fen);
    }
}

TEST(Position, KeysMatchRecomputation)
{
    const Position start;
    const auto [key, pawn_key] = start.compute_keys();
    EXPECT_EQ(key, start.key());
    EXPECT_EQ(pawn_key, start.pawn_key());
}

// Plays random games and checks everything make_move and unmake_move keep up to date. The
// second start position is there for its promotions, castling and en passant.
TEST(Position, RandomGamesKeepStateInStep)
{
    std::mt19937 rng(11);
    int promotions = 0;
    int castles = 0;
    int en_passants = 0;
    for (int game = 0; game < 200; ++game)
    {
        Position pos(game % 2 ? "r3k2r/P1P2pP1/8/3pP3/3Pp3/8/p1p2Pp1/R3K2R w KQkq d6 0 1"
                              : STARTING_FEN);
        const auto check = [&](const std::string& fen)
        {
            const Position fresh(fen);
            ASSERT_EQ(pos.compute_keys(), std::pair(pos.key(), pos.pawn_key())) << fen;
            ASSERT_TRUE(pos.placement() == fresh.placement()) << fen;
            ASSERT_EQ(pos.phase(), fresh.phase()) << fen;
            Bitboard all = 0;
            for (Color color : {WHITE, BLACK})
            {
                Bitboard side = 0;
                for (PieceType type = PAWN; type < PIECE_TYPE_NB; ++type)
                {
                    ASSERT_EQ(pos.pieces(color, type), fresh.pieces(color, type)) << fen;
                    side |= pos.pieces(color, type);
                }
                ASSERT_EQ(pos.occupied(color), side) << fen;
                all |= side;
            }
            ASSERT_EQ(pos.occupied_all(), all) << fen;
        };
        std::vector<std::string> fens{pos.fen()};
        for (int ply = 0; ply < 60; ++ply)
        {
            const auto moves = generate_legal(pos);
            if (moves.empty())
            {
                break;
            }
            Move move = moves[rng() % moves.size()];
            for (const Move candidate : moves)
            {  // rare, so taken half the time it is possible
                if (move_flags(candidate) == EP_CAPTURE && rng() % 2)
                {
                    move = candidate;
                }
            }
            const MoveFlags flags = move_flags(move);
            promotions += (flags & PROMOTION_BIT) != 0;
            castles += flags == KING_CASTLE || flags == QUEEN_CASTLE;
            en_passants += flags == EP_CAPTURE;
            pos.make_move(move);
            fens.push_back(pos.fen());
            check(fens.back());
        }
        while (fens.size() > 1)
        {
            pos.unmake_move();
            fens.pop_back();
            ASSERT_EQ(pos.fen(), fens.back());
            check(fens.back());
        }
    }
    EXPECT_GT(promotions, 20);
    EXPECT_GT(castles, 5);
    EXPECT_GT(en_passants, 5);
}

TEST(Position, EnPassantSquareKeptOnlyWhenCapturable)
{
    EXPECT_EQ(Position("rnbqkbnr/pppp1ppp/8/8/4p3/8/PPPPPPPP/RNBQKBNR b KQkq e3 0 1").ep_square(),
              NO_SQUARE);
    Position pos;
    pos.make_move(encode_move(12, 28, DOUBLE_PUSH));  // e2e4, no black pawn can capture
    EXPECT_EQ(pos.ep_square(), NO_SQUARE);
}

TEST(Position, EnPassantSquareNeedsAPawnThatJustMovedTwoSquares)
{
    EXPECT_EQ(Position("4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1").ep_square(), 43);
    EXPECT_EQ(Position("4k3/8/8/8/3Pp3/8/8/4K3 b - d3 0 1").ep_square(), 19);
    for (const char* fen : {
             "4k3/8/8/8/8/3P4/8/4K3 w - e4 0 1",     // not on the sixth rank
             "4k3/8/8/4P3/8/8/8/4K3 w - d6 0 1",     // nothing to capture
             "4k3/8/8/3nP3/8/8/8/4K3 w - d6 0 1",    // a knight in the pawn's place
             "4k3/8/8/3PP3/8/8/8/4K3 w - d6 0 1",    // the side's own pawn
             "4k3/8/3n4/3pP3/8/8/8/4K3 w - d6 0 1",  // the pawn passed over a piece
             "4k3/3n4/8/3pP3/8/8/8/4K3 w - d6 0 1",  // its starting square is taken
         })
    {
        EXPECT_EQ(Position(fen).ep_square(), NO_SQUARE) << fen;
    }
}

TEST(Position, RejectsInvalidFen)
{
    for (const char* fen : {
             "8/8 w",                                 // too few fields
             "8/8/8/8/8/8/8/8 w - -",                 // no kings
             "4k3/8/8/8/8/8/8/4K3 x - -",             // no such side
             "4k3/8/8/8/8/8/8/4K3 w - - a 1",         // the halfmove clock is not a number
             "4k3/8/8/8/8/8/8/4K3 w - - -1 1",        // nor may it be negative
             "4k3/8/8/8/8/8/8/4K3 w - - 0 99999999",  // absurd move number
             "4k3/8/8/8/8/8/8/4K4 w - -",             // nine files
             "4k3/8/8/8/8/8/8/4K2 w - -",             // seven files
             "4k3/8/8/8/8/8/4K3 w - -",               // seven ranks
             "4k3/8/8/8/4R3/8/8/4K3 w - -",           // Black is in check on White's move
         })
    {
        EXPECT_THROW(Position{fen}, FenError) << fen;
    }
}

TEST(Position, CastlingRightsNeedKingAndRookOnHomeSquares)
{
    // A right whose rook (or king) is missing would make move generation index past
    // the board; set_fen drops it, and the key must still match a recomputation.
    const std::pair<const char*, const char*> cases[] = {
        {"4k3/8/8/8/8/8/8/4K3 w K - 0 1", "-"},
        {"4k3/8/8/8/8/8/8/4K3 w KQkq - 0 1", "-"},
        {"r3k2r/8/8/8/8/8/8/3K3R w KQkq - 0 1", "kq"},
        {"4k3/8/8/8/8/8/8/R3K2r w KQ - 0 1", "Q"},
    };
    for (const auto& [fen, rights] : cases)
    {
        Position pos(fen);
        EXPECT_EQ(castling_rights_to_string(pos.castling_rights()), rights) << fen;
        const auto [key, pawn_key] = pos.compute_keys();
        EXPECT_EQ(key, pos.key()) << fen;
    }

    Position pos("4k3/8/8/8/8/8/8/4K3 w K - 0 1");
    EXPECT_EQ(pos.castling_rights(), 0);
    for (const Move move : generate_legal(pos))
    {
        EXPECT_NE(move_flags(move), KING_CASTLE) << move_to_uci(move);
        EXPECT_NE(move_flags(move), QUEEN_CASTLE) << move_to_uci(move);
    }
}

TEST(Position, MakeUnmakeRestoresEverythingAlongRandomGames)
{
    std::mt19937 rng(12345);
    for (int game = 0; game < 50; ++game)
    {
        Position pos;
        for (int ply = 0; ply < 120; ++ply)
        {
            const auto moves = generate_legal(pos);
            if (moves.empty())
            {
                break;
            }
            for (const Move move : moves)
            {
                const std::string before = pos.fen();
                const Key key = pos.key();
                pos.make_move(move);
                const auto [recomputed, pawn_key] = pos.compute_keys();
                ASSERT_EQ(recomputed, pos.key()) << before << " " << move_to_uci(move);
                ASSERT_EQ(pawn_key, pos.pawn_key());
                pos.unmake_move();
                ASSERT_EQ(pos.fen(), before);
                ASSERT_EQ(pos.key(), key);
            }
            pos.make_move(moves[rng() % moves.size()]);
        }
    }
}
