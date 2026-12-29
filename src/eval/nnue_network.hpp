/**
 * @file nnue_network.hpp
 * @brief The weights of the neural network, their file format and the output layer.
 *
 * docs/nnue.md describes the network, the integer arithmetic and the file.
 */
#pragma once

#include <array>
#include <cstdint>
#include <memory>
#include <span>
#include <stdexcept>
#include <string>

#include "types.hpp"

namespace ce::nnue
{

inline constexpr int INPUTS = COLOR_NB * PIECE_TYPE_NB * SQUARE_NB;
inline constexpr int HIDDEN = 128;
inline constexpr int QA = 255;  // scale of the first layer
inline constexpr int QB = 64;   // scale of the output weights
inline constexpr int MAX_SCALE = 1000;

// The first layer's result for one side's view of the board.
using Accumulator = std::array<std::int16_t, HIDDEN>;

struct Network
{
    alignas(64) std::array<Accumulator, INPUTS> feature_weights;
    alignas(64) Accumulator feature_biases;
    // For the side to move, then for the opponent.
    alignas(64) std::array<Accumulator, COLOR_NB> output_weights;
    std::int16_t output_bias;
    int scale;  // centipawns for an output of 1
};

struct NetworkError : std::runtime_error
{
    using std::runtime_error::runtime_error;
};

// Both throw NetworkError for anything but a complete network whose weights cannot overflow.
std::shared_ptr<const Network> parse_network(std::span<const std::uint8_t> bytes);
std::shared_ptr<const Network> load_network(const std::string& path);

// The network that is compiled into the program. CMakeLists.txt names its file.
std::shared_ptr<const Network> built_in_network();

// The sum of clamp(a, 0, QA)^2 * w over one accumulator. Both versions give the same integers.
std::int32_t output_sum_plain(const Accumulator& accumulator, const Accumulator& weights);
#ifdef __AVX2__
std::int32_t output_sum_avx2(const Accumulator& accumulator, const Accumulator& weights);
#endif

// The output layer, in centipawns for the side to move.
int output(const Network& network, const Accumulator& own, const Accumulator& enemy);

}  // namespace ce::nnue
