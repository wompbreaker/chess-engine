#include "core/pyutil.hpp"

#include <cctype>
#include <charconv>
#include <cstdio>

#include "core/types.hpp"

namespace ce {

std::string square_name(Square square) {
    if (square == NO_SQUARE) return "-";
    return {static_cast<char>('a' + (square & 7)), static_cast<char>('1' + (square >> 3))};
}

std::string castling_rights_to_string(int rights) {
    if (rights == 0) return "-";
    std::string text;
    for (int i = 0; i < 4; ++i) {
        if (rights & (1 << i)) text += "KQkq"[i];
    }
    return text;
}

namespace py {

namespace {
bool is_space(char c) { return std::isspace(static_cast<unsigned char>(c)) != 0; }
}  // namespace

std::vector<std::string> split(std::string_view text) {
    std::vector<std::string> parts;
    std::size_t index = 0;
    while (index < text.size()) {
        while (index < text.size() && is_space(text[index])) ++index;
        const std::size_t start = index;
        while (index < text.size() && !is_space(text[index])) ++index;
        if (index > start) parts.emplace_back(text.substr(start, index - start));
    }
    return parts;
}

std::string repr(std::string_view text) {
    const bool has_single = text.find('\'') != std::string_view::npos;
    const bool has_double = text.find('"') != std::string_view::npos;
    const char quote = has_single && !has_double ? '"' : '\'';
    std::string out(1, quote);
    for (const char c : text) {
        const auto u = static_cast<unsigned char>(c);
        if (c == '\\' || c == quote) {
            out += '\\';
            out += c;
        } else if (c == '\n') {
            out += "\\n";
        } else if (c == '\r') {
            out += "\\r";
        } else if (c == '\t') {
            out += "\\t";
        } else if (u < 0x20 || u == 0x7F) {
            char buffer[8];
            std::snprintf(buffer, sizeof buffer, "\\x%02x", u);
            out += buffer;
        } else {
            out += c;
        }
    }
    out += quote;
    return out;
}

std::optional<std::int64_t> parse_int(std::string_view text) {
    std::size_t begin = 0;
    std::size_t end = text.size();
    while (begin < end && is_space(text[begin])) ++begin;
    while (end > begin && is_space(text[end - 1])) --end;
    std::string_view digits = text.substr(begin, end - begin);
    bool negative = false;
    if (!digits.empty() && (digits[0] == '+' || digits[0] == '-')) {
        negative = digits[0] == '-';
        digits.remove_prefix(1);
    }
    // Python allows single underscores between digits.
    std::string clean;
    for (std::size_t i = 0; i < digits.size(); ++i) {
        const char c = digits[i];
        if (c == '_' && i > 0 && i + 1 < digits.size() && digits[i - 1] != '_') continue;
        if (c < '0' || c > '9') return std::nullopt;
        clean += c;
    }
    if (clean.empty()) return std::nullopt;
    std::int64_t value = 0;
    const auto [ptr, ec] = std::from_chars(clean.data(), clean.data() + clean.size(), value);
    if (ec != std::errc{} || ptr != clean.data() + clean.size()) return std::nullopt;
    return negative ? -value : value;
}

bool isdigit(std::string_view text) {
    if (text.empty()) return false;
    for (const char c : text) {
        if (c < '0' || c > '9') return false;
    }
    return true;
}

std::string join(const std::vector<std::string>& parts, std::string_view separator) {
    std::string out;
    for (std::size_t i = 0; i < parts.size(); ++i) {
        if (i) out += separator;
        out += parts[i];
    }
    return out;
}

std::string lower(std::string_view text) {
    std::string out(text);
    for (char& c : out) c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    return out;
}

}  // namespace py
}  // namespace ce
