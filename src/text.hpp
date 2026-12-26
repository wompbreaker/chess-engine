/**
 * @file text.hpp
 * @brief Small string helpers for the UCI protocol and FEN parsing.
 */
#pragma once

#include <cstdint>
#include <optional>
#include <string>
#include <string_view>
#include <vector>

namespace ce::text
{

// Split on runs of whitespace, dropping empty parts.
std::vector<std::string> split(std::string_view text);
std::string join(const std::vector<std::string>& parts, std::string_view separator);
std::string lower(std::string_view text);

// A whole decimal integer; nullopt if `text` is anything else. Values that do not fit
// saturate, so an absurd option or limit acts as "very large" instead of being misread.
std::optional<std::int64_t> parse_int(std::string_view text);

}  // namespace ce::text
