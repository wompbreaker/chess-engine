/**
 * @file text.cpp
 * @brief String splitting, joining and number parsing.
 */

#include "text.hpp"

#include <cctype>
#include <charconv>
#include <limits>

namespace ce::text
{

namespace
{
bool is_space(char c) { return std::isspace(static_cast<unsigned char>(c)) != 0; }
}  // namespace

std::vector<std::string> split(std::string_view text)
{
    std::vector<std::string> parts;
    std::size_t index = 0;
    while (index < text.size())
    {
        while (index < text.size() && is_space(text[index]))
        {
            ++index;
        }
        const std::size_t start = index;
        while (index < text.size() && !is_space(text[index]))
        {
            ++index;
        }
        if (index > start)
        {
            parts.emplace_back(text.substr(start, index - start));
        }
    }
    return parts;
}

std::string join(const std::vector<std::string>& parts, std::string_view separator)
{
    std::string out;
    for (std::size_t i = 0; i < parts.size(); ++i)
    {
        if (i)
        {
            out += separator;
        }
        out += parts[i];
    }
    return out;
}

std::string lower(std::string_view text)
{
    std::string out(text);
    for (char& c : out)
    {
        c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    }
    return out;
}

std::optional<std::int64_t> parse_int(std::string_view text)
{
    std::int64_t value = 0;
    const char* const end = text.data() + text.size();
    const auto [ptr, ec] = std::from_chars(text.data(), end, value);
    if (ptr != end || ec == std::errc::invalid_argument)
    {
        return std::nullopt;
    }
    if (ec == std::errc::result_out_of_range)
    {
        using Limits = std::numeric_limits<std::int64_t>;
        return text.front() == '-' ? Limits::min() : Limits::max();
    }
    return value;
}

}  // namespace ce::text
