// What distinguishes each engine version. One binary is built per version (app/main.cpp
// picks the traits at compile time); everything else is shared code.
#pragma once

#include <string_view>

#include "core/search/searcher.hpp"

namespace ce {

enum class Version { V3_5, V4, V5, V6, V7, V8, V8_1 };

enum class Brain {
    OnePlyMaterial,   // v3.5: best material balance after one ply, random among ties
    OnePlyClassical,  // v4: best classical evaluation after one ply, random among ties
    SearchV5,         // v5: alpha-beta with quiescence
    SearchV6,         // v6 to v8.1: TT, SEE ordering, null move, LMR
};

struct VersionTraits {
    Version version;
    std::string_view tag;             // git tag of the Python reference
    std::string_view python_version;  // engine.__version__ at that tag
    Brain brain;

    bool at_least(Version other) const { return version >= other; }

    // v7 added the worker thread, `ponder`/`ponderhit`, `searchmoves` and more options.
    bool full_uci() const { return at_least(Version::V7); }
    // From v6 the Hash option does something and `info` reports hashfull.
    bool has_tt() const { return brain == Brain::SearchV6; }

    SearcherV6Config searcher_v6_config() const {
        SearcherV6Config config;
        config.persistent_root_moves = at_least(Version::V7);
        if (at_least(Version::V8_1)) {
            config.tt = {16, 0xFF, true};
        } else {
            // v6-v8 sized the table at 32 bytes per entry and never wrapped the generation.
            config.tt = {32, 0xFFFFF, false};
        }
        return config;
    }
};

inline constexpr VersionTraits VERSIONS[] = {
    {Version::V3_5, "v3.5", "0.3.5", Brain::OnePlyMaterial},
    {Version::V4, "v4", "0.4.0", Brain::OnePlyClassical},
    {Version::V5, "v5", "0.4.0", Brain::SearchV5},
    {Version::V6, "v6", "0.4.0", Brain::SearchV6},
    {Version::V7, "v7", "0.5.0", Brain::SearchV6},
    {Version::V8, "v8", "0.6.0", Brain::SearchV6},
    {Version::V8_1, "v8.1", "0.6.0", Brain::SearchV6},
};

constexpr const VersionTraits* find_version(std::string_view tag) {
    for (const auto& traits : VERSIONS) {
        if (traits.tag == tag) return &traits;
    }
    return nullptr;
}

constexpr bool is_known_version(std::string_view tag) {
    for (const auto& traits : VERSIONS) {
        if (traits.tag == tag) return true;
    }
    return false;
}

}  // namespace ce
