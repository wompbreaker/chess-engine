#include <gtest/gtest.h>

#include <random>
#include <utility>

#include "core/movegen.hpp"
#include "core/position.hpp"

using namespace ce;

TEST(Position, FenRoundTrips) {
    for (const char* fen : {
             STARTING_FEN,
             "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1",
             "8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1",
             "rnbqkbnr/ppp1p1pp/8/3pPp2/8/8/PPPP1PPP/RNBQKBNR w KQkq f6 0 3",
         }) {
        EXPECT_EQ(Position(fen).fen(), fen);
    }
}

TEST(Position, KeysMatchPythonAndRecomputation) {
    // Zobrist keys are generated from the Python engine, so they must agree exactly.
    const Position start;
    EXPECT_EQ(start.to_string().substr(start.to_string().rfind("key: ")), "key: ca8073ac4f7a0caf");
    const auto [key, pawn_key] = start.compute_keys();
    EXPECT_EQ(key, start.key());
    EXPECT_EQ(pawn_key, start.pawn_key());
}

TEST(Position, EnPassantSquareKeptOnlyWhenCapturable) {
    EXPECT_EQ(Position("rnbqkbnr/pppp1ppp/8/8/4p3/8/PPPPPPPP/RNBQKBNR b KQkq e3 0 1").ep_square(),
              NO_SQUARE);
    Position pos;
    pos.make_move(make_move(12, 28, DOUBLE_PUSH));  // e2e4, no black pawn can capture
    EXPECT_EQ(pos.ep_square(), NO_SQUARE);
}

TEST(Position, RejectsInvalidFenWithPythonMessages) {
    const auto message = [](const std::string& fen) {
        try {
            Position pos(fen);
        } catch (const FenError& error) {
            return std::string(error.what());
        }
        return std::string("no error");
    };
    EXPECT_EQ(message("8/8 w"), "FEN needs at least 4 fields, got 2: '8/8 w'");
    EXPECT_EQ(message("8/8/8/8/8/8/8/8 w - -"),
              "FEN must have exactly one king per side: '8/8/8/8/8/8/8/8 w - -'");
    EXPECT_EQ(message("4k3/8/8/8/8/8/8/4K3 x - -"),
              "invalid side to move 'x' in FEN: '4k3/8/8/8/8/8/8/4K3 x - -'");
    EXPECT_EQ(message("4k3/8/8/8/8/8/8/4K3 w - - a 1"),
              "invalid literal for int() with base 10: 'a'");
}

TEST(Position, CastlingRightsNeedKingAndRookOnHomeSquares) {
    // A right whose rook (or king) is missing would make move generation index past
    // the board; set_fen drops it, and the key must still match a recomputation.
    const std::pair<const char*, const char*> cases[] = {
        {"4k3/8/8/8/8/8/8/4K3 w K - 0 1", "-"},
        {"4k3/8/8/8/8/8/8/4K3 w KQkq - 0 1", "-"},
        {"r3k2r/8/8/8/8/8/8/3K3R w KQkq - 0 1", "kq"},
        {"4k3/8/8/8/8/8/8/R3K2r w KQ - 0 1", "Q"},
    };
    for (const auto& [fen, rights] : cases) {
        Position pos(fen);
        EXPECT_EQ(castling_rights_to_string(pos.castling_rights()), rights) << fen;
        const auto [key, pawn_key] = pos.compute_keys();
        EXPECT_EQ(key, pos.key()) << fen;
    }

    Position pos("4k3/8/8/8/8/8/8/4K3 w K - 0 1");
    EXPECT_EQ(pos.castling_rights(), 0);
    for (const Move move : generate_legal(pos)) {
        EXPECT_NE(move_flags(move), KING_CASTLE) << move_to_uci(move);
        EXPECT_NE(move_flags(move), QUEEN_CASTLE) << move_to_uci(move);
    }
}

TEST(Position, MakeUnmakeRestoresEverythingAlongRandomGames) {
    std::mt19937 rng(12345);
    for (int game = 0; game < 50; ++game) {
        Position pos;
        for (int ply = 0; ply < 120; ++ply) {
            const auto moves = generate_legal(pos);
            if (moves.empty()) break;
            for (const Move move : moves) {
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
