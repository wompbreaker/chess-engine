/**
 * @file tt.hpp
 * @brief Transposition table: one 16-byte entry per slot, always a power of two of them.
 */
#pragma once

#include <cstddef>
#include <cstdint>
#include <optional>
#include <vector>

#include "search/huge_pages.hpp"
#include "types.hpp"

#ifdef _MSC_VER
#include <intrin.h>
#endif

namespace ce
{

// How a stored score relates to the real one: equal to it, at most it, or at least it.
using Bound = int;

inline constexpr Bound TT_EXACT = 0;
inline constexpr Bound TT_LOWER = 1;
inline constexpr Bound TT_UPPER = 2;

struct TTProbe
{
    int depth;
    int score;
    Bound bound;
    Move move;
};

class TranspositionTable
{
public:
    explicit TranspositionTable(int megabytes) { resize(megabytes); }

    void resize(int megabytes);
    void clear();
    void new_search() { generation_ = (generation_ + 1) & GENERATION_MASK; }
    std::optional<TTProbe> probe(Key key, int ply) const;
    void store(Key key, int ply, int depth, int score, Bound bound, Move move);
    // Starts loading the entry of a position that will be looked up soon.
    void prefetch(Key key) const
    {
#ifdef _MSC_VER
        _mm_prefetch(reinterpret_cast<const char*>(&entries_[key & mask_]), _MM_HINT_T0);
#else
        __builtin_prefetch(&entries_[key & mask_]);
#endif
    }
    int hashfull() const;
    std::size_t entry_count() const { return entries_.size(); }

private:
    static constexpr std::uint32_t GENERATION_MASK = 0xFF;

    struct Entry
    {
        Key key = 0;
        std::uint64_t data = 0;
    };
    static_assert(sizeof(Entry) == 16);

    std::vector<Entry, HugePageAllocator<Entry>> entries_;
    std::uint64_t mask_ = 0;
    std::uint32_t generation_ = 0;
    std::uint64_t entries_used_ = 0;
};

}  // namespace ce
