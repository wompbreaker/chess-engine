// Perft: leaf-node counts, mirroring src/engine/perft.py.
#pragma once

#include <cstdint>
#include <map>
#include <string>

#include "core/position.hpp"

namespace ce {

std::uint64_t perft(Position& pos, int depth);
// Node counts per legal root move, keyed (and so sorted) by UCI string.
std::map<std::string, std::uint64_t> divide(Position& pos, int depth);

}  // namespace ce
