// Transposition table, mirroring search/tt.py.
//
// The replacement policy is identical from v6 to v8.1. Two details differ by version and
// are parameters here: v8.1 sizes the table at 16 bytes per entry (v6-v8 used 32), and
// v8.1 keeps an 8-bit generation that a resize resets.
#pragma once

#include <cstdint>
#include <optional>
#include <vector>

#include "core/types.hpp"

namespace ce {

inline constexpr int TT_EXACT = 0;
inline constexpr int TT_LOWER = 1;
inline constexpr int TT_UPPER = 2;

struct TTConfig {
    int bytes_per_entry = 16;
    std::uint32_t generation_mask = 0xFF;
    bool resize_resets_generation = true;
};

struct TTProbe {
    int depth;
    int score;
    int bound;
    Move move;
};

class TranspositionTable {
public:
    TranspositionTable(int megabytes, TTConfig config);

    void resize(int megabytes);
    void clear();
    void new_search() { generation_ = (generation_ + 1) & config_.generation_mask; }
    std::optional<TTProbe> probe(Key key, int ply) const;
    void store(Key key, int ply, int depth, int score, int bound, Move move);
    int hashfull() const;
    std::size_t entry_count() const { return entries_.size(); }

private:
    struct Entry {
        Key key = 0;
        std::uint64_t data = 0;
    };

    TTConfig config_;
    std::vector<Entry> entries_;
    std::uint64_t mask_ = 0;
    std::uint32_t generation_ = 0;
    std::uint64_t entries_used_ = 0;
};

}  // namespace ce
