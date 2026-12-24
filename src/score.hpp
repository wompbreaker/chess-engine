#pragma once

namespace ce {

// A (midgame, endgame) pair in centipawns, interpolated by game phase at the end.
struct Score {
    int mg = 0;
    int eg = 0;
};

}  // namespace ce
