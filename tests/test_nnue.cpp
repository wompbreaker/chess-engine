/**
 * @file test_nnue.cpp
 * @brief Tests of the neural network evaluation, with random networks.
 */

#include <gtest/gtest.h>

#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <fstream>
#include <functional>
#include <random>
#include <string>
#include <vector>

#include "eval/nnue.hpp"
#include "movegen.hpp"
#include "search/searcher.hpp"
#include "uci/engine.hpp"

using namespace ce;

namespace
{

using Bytes = std::vector<std::uint8_t>;

// Where docs/nnue.md puts everything, counted in weights after the header.
constexpr std::size_t HEADER_SIZE = 32;
constexpr std::size_t PAYLOAD_SIZE = 197'440;
constexpr std::size_t FEATURE_BIASES = 768 * 128;
constexpr std::size_t OUTPUT_WEIGHTS = FEATURE_BIASES + 128;
constexpr std::size_t OUTPUT_BIAS = OUTPUT_WEIGHTS + 256;

void put(Bytes& bytes, std::size_t at, std::uint64_t value, int size)
{
    for (int i = 0; i < size; ++i)
    {
        bytes.at(at + i) = static_cast<std::uint8_t>(value >> (8 * i));
    }
}

void put_checksum(Bytes& file)
{
    std::uint64_t hash = 14695981039346656037u;
    for (std::size_t i = HEADER_SIZE; i < file.size(); ++i)
    {
        hash = (hash ^ file[i]) * 1099511628211u;
    }
    put(file, 24, hash, 8);
}

Bytes make_file(const std::function<int(std::size_t)>& weight)
{
    Bytes file(HEADER_SIZE + PAYLOAD_SIZE);
    const std::string magic = "CENN";
    std::copy(magic.begin(), magic.end(), file.begin());
    put(file, 4, 1, 4);
    put(file, 8, 128, 4);
    put(file, 12, 255, 2);
    put(file, 14, 64, 2);
    put(file, 16, 400, 2);
    put(file, 20, PAYLOAD_SIZE, 4);
    for (std::size_t i = 0; i <= OUTPUT_BIAS; ++i)
    {
        put(file, HEADER_SIZE + 2 * i, static_cast<std::uint64_t>(weight(i)), 2);
    }
    put_checksum(file);
    return file;
}

// Small enough weights that most accumulator values are neither below 0 nor above 255.
Bytes random_file(unsigned seed)
{
    std::mt19937 rng(seed);
    const auto between = [&](int low, int high)
    { return low + static_cast<int>(rng() % static_cast<unsigned>(high - low + 1)); };
    return make_file(
        [&](std::size_t i)
        {
            if (i < FEATURE_BIASES)
            {
                return between(-40, 40);
            }
            return i < OUTPUT_WEIGHTS ? between(0, 200) : between(-127, 127);
        });
}

int weight_at(const Bytes& file, std::size_t index)
{
    const std::size_t at = HEADER_SIZE + 2 * index;
    return static_cast<std::int16_t>(file[at] | (file[at + 1] << 8));
}

// The score from the formulas in docs/nnue.md, sharing no code with the engine.
int reference_score(const Bytes& file, const Position& pos)
{
    std::int64_t sum = 0;
    for (int half = 0; half < 2; ++half)
    {
        const bool black_view = (pos.side_to_move() == BLACK) != (half == 1);
        for (std::size_t neuron = 0; neuron < 128; ++neuron)
        {
            std::int64_t value = weight_at(file, FEATURE_BIASES + neuron);
            for (int square = 0; square < 64; ++square)
            {
                const Piece piece = pos.piece_on(square);
                if (piece == NO_PIECE)
                {
                    continue;
                }
                const bool black_piece = piece >= 6;
                const int feature = 384 * (black_piece != black_view) + 64 * (piece % 6) +
                                    (black_view ? square ^ 56 : square);
                value += weight_at(file, static_cast<std::size_t>(feature) * 128 + neuron);
            }
            value = std::clamp<std::int64_t>(value, 0, 255);
            const std::size_t output = OUTPUT_WEIGHTS + 128 * static_cast<std::size_t>(half);
            sum += value * value * weight_at(file, output + neuron);
        }
    }
    const std::int64_t score = (sum / 255 + weight_at(file, OUTPUT_BIAS)) * 400 / (255 * 64);
    return static_cast<int>(std::clamp<std::int64_t>(score, -20'000, 20'000));
}

// Castling both ways, en passant, promotions with and without capture, and few pieces.
const char* const POSITIONS[] = {
    STARTING_FEN,
    "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1",
    "r3k2r/Pppp1ppp/1b3nbN/nP6/BBP1P3/q4N2/Pp1P2PP/R2Q1RK1 w kq - 0 1",
    "n1n5/PPPk4/8/8/8/8/4Kppp/5N1N b - - 0 1",
    "8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1",
};

// The same position with colours swapped and the board flipped, without rights that do not matter.
std::string mirrored_fen(const Position& pos)
{
    std::string fen;
    for (int rank = 0; rank < 8; ++rank)
    {
        for (int file = 0; file < 8; ++file)
        {
            const Piece piece = pos.piece_on(make_square(file, rank));
            fen += piece == NO_PIECE ? '1' : PIECE_TO_CHAR[(piece + 6) % 12];
        }
        fen += rank < 7 ? "/" : "";
    }
    return fen + (pos.side_to_move() == WHITE ? " b - - 0 1" : " w - - 0 1");
}

// Computes everything again for every position, to compare with the incremental updates.
class RefreshingEvaluator final : public Evaluator
{
public:
    explicit RefreshingEvaluator(std::shared_ptr<const nnue::Network> network)
        : evaluator_(std::move(network))
    {
    }
    int evaluate(const Position& pos) override
    {
        evaluator_.reset(pos);
        return evaluator_.evaluate(pos);
    }
    void reset(const Position&) override {}

private:
    NnueEvaluator evaluator_;
};

}  // namespace

TEST(Nnue, ScoresMatchAnIndependentCalculation)
{
    for (const unsigned seed : {1u, 2u, 3u})
    {
        const Bytes file = random_file(seed);
        NnueEvaluator evaluator(nnue::parse_network(file));
        for (const char* fen : POSITIONS)
        {
            const Position pos(fen);
            evaluator.reset(pos);
            EXPECT_EQ(evaluator.evaluate(pos), reference_score(file, pos)) << fen;
        }
    }
}

TEST(Nnue, ScaleComesFromTheFile)
{
    Bytes file = make_file([](std::size_t i) { return i == OUTPUT_BIAS ? 255 * 64 : 0; });
    for (const int scale : {1, 240, 1000})
    {
        put(file, 16, static_cast<std::uint64_t>(scale), 2);
        NnueEvaluator evaluator(nnue::parse_network(file));
        EXPECT_EQ(evaluator.evaluate(Position()), scale);
    }
}

TEST(Nnue, IncrementalUpdatesMatchAFullRefresh)
{
    const auto network = nnue::parse_network(random_file(4));
    NnueEvaluator incremental(network);
    NnueEvaluator fresh(network);
    std::mt19937 rng(11);
    int seen[16] = {};
    const auto expect_same = [&](const Position& pos)
    {
        fresh.reset(pos);
        ASSERT_EQ(incremental.accumulators(), fresh.accumulators()) << pos.fen();
        ASSERT_EQ(incremental.evaluate(pos), fresh.evaluate(pos)) << pos.fen();
    };
    for (int game = 0; game < 200; ++game)
    {
        Position pos(POSITIONS[game % std::size(POSITIONS)]);
        incremental.reset(pos);
        std::vector<Move> line;
        for (int step = 0; step < 150; ++step)
        {
            const auto moves = generate_legal(pos);
            const bool take_back =
                !line.empty() && (moves.empty() || line.size() == 100 || rng() % 4 == 0);
            if (take_back)
            {
                pos.unmake_move();
                incremental.on_unmake(pos, line.back());
                line.pop_back();
            }
            else if (moves.empty())
            {
                break;
            }
            else
            {
                const Move move = moves[rng() % moves.size()];
                pos.make_move(move);
                incremental.on_make(pos, move);
                line.push_back(move);
                ++seen[move_flags(move)];
            }
            // Leaving some positions out gives chains of moves that are not computed yet.
            if (rng() % 3 != 0)
            {
                ASSERT_NO_FATAL_FAILURE(expect_same(pos));
            }
        }
    }
    for (const MoveFlags flags : {QUIET, DOUBLE_PUSH, KING_CASTLE, QUEEN_CASTLE, CAPTURE,
                                  EP_CAPTURE, PROMO_KNIGHT, PROMO_QUEEN, PROMO_CAPTURE_QUEEN})
    {
        EXPECT_GT(seen[flags], 0) << "no move with flags " << flags;
    }
}

TEST(Nnue, ColourMirrorScoresIdentically)
{
    NnueEvaluator evaluator(nnue::parse_network(random_file(5)));
    for (const char* fen : POSITIONS)
    {
        const Position pos(fen);
        const Position mirrored(mirrored_fen(pos));
        evaluator.reset(pos);
        const int score = evaluator.evaluate(pos);
        evaluator.reset(mirrored);
        EXPECT_EQ(evaluator.evaluate(mirrored), score) << fen;
    }
}

TEST(Nnue, LargestWeightsDoNotOverflow)
{
    for (const int sign : {1, -1})
    {
        const Bytes file = make_file(
            [&](std::size_t i)
            {
                if (i < OUTPUT_WEIGHTS)
                {
                    return 505;
                }
                return sign * (i < OUTPUT_BIAS ? 127 : 32767);
            });
        const Position pos;
        NnueEvaluator evaluator(nnue::parse_network(file));
        evaluator.reset(pos);
        EXPECT_EQ(evaluator.accumulators()[WHITE][0], 33 * 505);
        EXPECT_EQ(evaluator.evaluate(pos), sign * NnueEvaluator::MAX_EVALUATION);
        EXPECT_EQ(evaluator.evaluate(pos), reference_score(file, pos));
    }
}

#ifdef __AVX2__
TEST(Nnue, PlainAndAvx2OutputsAreIdentical)
{
    std::mt19937 rng(6);
    alignas(64) nnue::Accumulator accumulator;
    alignas(64) nnue::Accumulator weights;
    const int limits[] = {300, 32767};
    for (int round = 0; round < 2000; ++round)
    {
        const int limit = limits[round % 2];
        for (std::size_t i = 0; i < accumulator.size(); ++i)
        {
            accumulator[i] =
                static_cast<std::int16_t>(static_cast<int>(rng() % (2 * limit + 1)) - limit);
            weights[i] = static_cast<std::int16_t>(static_cast<int>(rng() % 255) - 127);
        }
        ASSERT_EQ(nnue::output_sum_avx2(accumulator, weights),
                  nnue::output_sum_plain(accumulator, weights));
    }
}
#endif

TEST(Nnue, SearchKeepsTheAccumulatorsInStep)
{
    const auto network = nnue::parse_network(random_file(7));
    for (const char* fen : POSITIONS)
    {
        const auto search = [&](Evaluator& evaluator, std::optional<std::int64_t> nodes)
        {
            Position pos(fen);
            Searcher searcher(evaluator, 16);
            SearchLimits limits;
            limits.depth = 6;
            limits.nodes = nodes;
            return searcher.search(pos, limits, {}, SearchSignals{});
        };
        NnueEvaluator incremental(network);
        RefreshingEvaluator refreshing(network);
        // The first search is aborted somewhere in the tree.
        search(incremental, 1500);
        const SearchResult actual = search(incremental, 20'000);
        const SearchResult expected = search(refreshing, 20'000);
        EXPECT_EQ(actual.nodes, expected.nodes) << fen;
        EXPECT_EQ(actual.score, expected.score) << fen;
        EXPECT_EQ(actual.pv, expected.pv) << fen;
    }
}

TEST(Nnue, WrongFilesAreRejected)
{
    const Bytes good = random_file(8);
    ASSERT_NO_THROW(nnue::parse_network(good));
    const auto rejects = [](const Bytes& file, const std::string& message)
    {
        try
        {
            nnue::parse_network(file);
        }
        catch (const nnue::NetworkError& error)
        {
            return error.what() == message;
        }
        return false;
    };
    const auto changed = [&](std::size_t at, int value)
    {
        Bytes file = good;
        put(file, at, static_cast<std::uint64_t>(value), 2);
        return file;
    };
    const auto with_weight = [&](std::size_t index, int value)
    {
        Bytes file = changed(HEADER_SIZE + 2 * index, value);
        put_checksum(file);
        return file;
    };

    EXPECT_TRUE(rejects({}, "not a network file"));
    EXPECT_TRUE(rejects(changed(0, 0), "not a network file"));
    EXPECT_TRUE(rejects(changed(4, 2), "unknown format version"));
    EXPECT_TRUE(rejects(changed(8, 256), "wrong accumulator size"));
    EXPECT_TRUE(rejects(changed(12, 181), "wrong scales"));
    EXPECT_TRUE(rejects(changed(14, 32), "wrong scales"));
    EXPECT_TRUE(rejects(changed(16, 0), "the output scale is out of range"));
    EXPECT_TRUE(rejects(changed(16, 1001), "the output scale is out of range"));
    EXPECT_TRUE(rejects(changed(18, 1), "the reserved field is not 0"));
    EXPECT_TRUE(rejects(changed(20, 0), "wrong size"));
    EXPECT_TRUE(rejects(Bytes(good.begin(), good.end() - 1), "wrong size"));
    EXPECT_TRUE(rejects(Bytes(good.begin(), good.begin() + 32), "wrong size"));
    Bytes longer = good;
    longer.push_back(0);
    EXPECT_TRUE(rejects(longer, "wrong size"));
    Bytes damaged = good;
    damaged[100'000] ^= 1;
    EXPECT_TRUE(rejects(damaged, "wrong checksum"));

    EXPECT_NO_THROW(nnue::parse_network(with_weight(0, -505)));
    EXPECT_TRUE(rejects(with_weight(0, 506), "a weight is out of range"));
    EXPECT_TRUE(rejects(with_weight(FEATURE_BIASES, -506), "a weight is out of range"));
    EXPECT_TRUE(rejects(with_weight(OUTPUT_WEIGHTS, 128), "a weight is out of range"));
}

TEST(Nnue, EvalFileSelectsTheEvaluation)
{
    const Bytes file = random_file(9);
    const std::string path = testing::TempDir() + "nnue test " + std::to_string(rand()) + ".nnue";
    std::ofstream(path, std::ios::binary)
        .write(reinterpret_cast<const char*>(file.data()),
               static_cast<std::streamsize>(file.size()));

    std::vector<std::string> lines;
    UciEngine engine([&](const std::string& line) { lines.push_back(line); });
    const auto score_of_start = [&]
    {
        engine.handle("eval");
        return lines.back();
    };
    const std::string built_in = score_of_start();
    engine.handle("setoption name EvalFile value classical");
    const std::string classical = score_of_start();
    ASSERT_NE(built_in, classical);
    const std::string network =
        "score " + std::to_string(reference_score(file, Position())) + " cp (side to move)";
    ASSERT_NE(network, classical);

    engine.handle("setoption name EvalFile value " + path);
    EXPECT_EQ(lines.back(), "info string evaluation: " + path);
    EXPECT_EQ(score_of_start(), network);
    engine.handle("setoption name EvalFile value missing.nnue");
    EXPECT_EQ(score_of_start(), network);
    engine.handle("setoption name EvalFile value classical");
    EXPECT_EQ(score_of_start(), classical);
    engine.handle("setoption name EvalFile value built-in");
    EXPECT_EQ(score_of_start(), built_in);
    std::remove(path.c_str());
}
