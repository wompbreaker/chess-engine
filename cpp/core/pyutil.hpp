// Small helpers that reproduce Python semantics the engine's text output depends on.
#pragma once

#include <cstdint>
#include <optional>
#include <string>
#include <string_view>
#include <vector>

namespace ce::py {

// ``str.split()`` with no arguments: split on runs of whitespace, dropping empties.
std::vector<std::string> split(std::string_view text);

// ``repr(str)`` for the plain ASCII strings the engine puts in error messages.
std::string repr(std::string_view text);

// ``int(text)``; nullopt where Python would raise ValueError.
std::optional<std::int64_t> parse_int(std::string_view text);

// ``str.isdigit()`` for ASCII text.
bool isdigit(std::string_view text);

// ``a // b``: division rounding towards negative infinity.
constexpr int floor_div(int a, int b) {
    const int q = a / b;
    return (a % b != 0 && ((a < 0) != (b < 0))) ? q - 1 : q;
}

std::string join(const std::vector<std::string>& parts, std::string_view separator);

std::string lower(std::string_view text);

}  // namespace ce::py
