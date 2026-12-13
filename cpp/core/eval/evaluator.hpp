// The interface the search depends on, mirroring src/engine/eval/__init__.py.
// Scores are centipawns from the side to move's point of view.
#pragma once

#include "core/position.hpp"

namespace ce {

class Evaluator {
public:
    virtual ~Evaluator() = default;
    virtual int evaluate(const Position& pos) = 0;
    // Discard any cached state and resynchronise with ``pos``.
    virtual void reset(const Position& pos) = 0;
    virtual void on_make(const Position&, Move) {}
    virtual void on_unmake(const Position&, Move) {}
};

}  // namespace ce
