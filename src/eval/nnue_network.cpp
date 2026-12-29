/**
 * @file nnue_network.cpp
 * @brief Reading network files, and the output layer in plain C++ and AVX2.
 */

#include "eval/nnue_network.hpp"

#include <algorithm>
#include <cstddef>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <iterator>
#include <type_traits>
#include <vector>

#ifdef __AVX2__
#include <immintrin.h>
#endif

namespace ce::nnue
{

namespace
{

constexpr char MAGIC[] = {'C', 'E', 'N', 'N'};
constexpr std::uint32_t FORMAT_VERSION = 1;
constexpr std::size_t HEADER_SIZE = 32;
constexpr std::size_t WEIGHTS_SIZE =
    sizeof(std::int16_t) * (INPUTS * HIDDEN + HIDDEN + COLOR_NB * HIDDEN + 1);
// The trainer pads its file to a multiple of 64 bytes.
constexpr std::size_t PAYLOAD_SIZE = (WEIGHTS_SIZE + 63) / 64 * 64;

// The trainer clips weights to 1.98. Within these limits no step can overflow.
constexpr int MAX_FEATURE_WEIGHT = 505;
constexpr int MAX_OUTPUT_WEIGHT = 127;

// Reads little-endian integers one after the other.
class Reader
{
public:
    explicit Reader(std::span<const std::uint8_t> bytes) : bytes_(bytes) {}

    template <typename T>
    T next()
    {
        std::uint64_t value = 0;
        for (std::size_t i = 0; i < sizeof(T); ++i)
        {
            value |= std::uint64_t{bytes_[i]} << (8 * i);
        }
        bytes_ = bytes_.subspan(sizeof(T));
        return static_cast<T>(static_cast<std::make_unsigned_t<T>>(value));
    }

    void read_weights(Accumulator& weights, int limit)
    {
        for (std::int16_t& weight : weights)
        {
            weight = next<std::int16_t>();
            if (std::abs(weight) > limit)
            {
                throw NetworkError("a weight is out of range");
            }
        }
    }

private:
    std::span<const std::uint8_t> bytes_;
};

std::uint64_t fnv1a(std::span<const std::uint8_t> bytes)
{
    std::uint64_t hash = 0xcbf29ce484222325;
    for (const std::uint8_t byte : bytes)
    {
        hash = (hash ^ byte) * 0x100000001b3;
    }
    return hash;
}

void require(bool condition, const char* message)
{
    if (!condition)
    {
        throw NetworkError(message);
    }
}

}  // namespace

std::shared_ptr<const Network> parse_network(std::span<const std::uint8_t> bytes)
{
    require(bytes.size() >= HEADER_SIZE && std::memcmp(bytes.data(), MAGIC, sizeof MAGIC) == 0,
            "not a network file");
    Reader header(bytes.subspan(sizeof MAGIC));
    require(header.next<std::uint32_t>() == FORMAT_VERSION, "unknown format version");
    require(header.next<std::uint32_t>() == HIDDEN, "wrong accumulator size");
    const bool same_scales = header.next<std::uint16_t>() == QA &&
                             header.next<std::uint16_t>() == QB &&
                             header.next<std::uint16_t>() == SCALE;
    require(same_scales, "wrong scales");
    require(header.next<std::uint16_t>() == 0, "the reserved field is not 0");

    const auto payload = bytes.subspan(HEADER_SIZE);
    require(header.next<std::uint32_t>() == PAYLOAD_SIZE && payload.size() == PAYLOAD_SIZE,
            "wrong size");
    require(header.next<std::uint64_t>() == fnv1a(payload), "wrong checksum");

    auto network = std::make_shared<Network>();
    Reader weights(payload);
    for (Accumulator& feature : network->feature_weights)
    {
        weights.read_weights(feature, MAX_FEATURE_WEIGHT);
    }
    weights.read_weights(network->feature_biases, MAX_FEATURE_WEIGHT);
    for (Accumulator& side : network->output_weights)
    {
        weights.read_weights(side, MAX_OUTPUT_WEIGHT);
    }
    network->output_bias = weights.next<std::int16_t>();
    return network;
}

std::shared_ptr<const Network> load_network(const std::string& path)
{
    std::ifstream file(path, std::ios::binary);
    require(file.is_open(), "cannot open the file");
    // One byte more than a network has is enough to see that a file is too long.
    std::vector<std::uint8_t> bytes(HEADER_SIZE + PAYLOAD_SIZE + 1);
    file.read(reinterpret_cast<char*>(bytes.data()), static_cast<std::streamsize>(bytes.size()));
    bytes.resize(static_cast<std::size_t>(file.gcount()));
    return parse_network(bytes);
}

std::int32_t output_sum_plain(const Accumulator& accumulator, const Accumulator& weights)
{
    std::int32_t sum = 0;
    for (std::size_t i = 0; i < accumulator.size(); ++i)
    {
        const int value = std::clamp<int>(accumulator[i], 0, QA);
        sum += value * weights[i] * value;
    }
    return sum;
}

#ifdef __AVX2__
std::int32_t output_sum_avx2(const Accumulator& accumulator, const Accumulator& weights)
{
    constexpr std::size_t LANES = sizeof(__m256i) / sizeof(std::int16_t);
    static_assert(HIDDEN % LANES == 0);
    const __m256i zero = _mm256_setzero_si256();
    const __m256i limit = _mm256_set1_epi16(QA);
    __m256i sums = zero;
    for (std::size_t i = 0; i < accumulator.size(); i += LANES)
    {
        const __m256i raw =
            _mm256_load_si256(reinterpret_cast<const __m256i*>(accumulator.data() + i));
        const __m256i weight =
            _mm256_load_si256(reinterpret_cast<const __m256i*>(weights.data() + i));
        const __m256i value = _mm256_min_epi16(_mm256_max_epi16(raw, zero), limit);
        // value * weight fits in 16 bits, so all 16 lanes are multiplied at once.
        const __m256i product = _mm256_mullo_epi16(value, weight);
        sums = _mm256_add_epi32(sums, _mm256_madd_epi16(product, value));
    }
    __m128i half = _mm_add_epi32(_mm256_castsi256_si128(sums), _mm256_extracti128_si256(sums, 1));
    half = _mm_add_epi32(half, _mm_shuffle_epi32(half, _MM_SHUFFLE(1, 0, 3, 2)));
    half = _mm_add_epi32(half, _mm_shuffle_epi32(half, _MM_SHUFFLE(2, 3, 0, 1)));
    return _mm_cvtsi128_si32(half);
}
#endif

int output(const Network& network, const Accumulator& own, const Accumulator& enemy)
{
#ifdef __AVX2__
    constexpr auto output_sum = output_sum_avx2;
#else
    constexpr auto output_sum = output_sum_plain;
#endif
    const std::int32_t sum =
        output_sum(own, network.output_weights[0]) + output_sum(enemy, network.output_weights[1]);
    const std::int64_t scaled = std::int64_t{sum / QA + network.output_bias} * SCALE;
    return static_cast<int>(scaled / (QA * QB));
}

}  // namespace ce::nnue
