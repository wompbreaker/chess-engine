// Classical tapered evaluation, mirroring src/engine/eval/classical.py (v4 to v8.1).
#pragma once

#include <array>
#include <vector>

#include "core/eval/evaluator.hpp"
#include "core/score.hpp"

namespace ce {

bool is_insufficient_material(const Position& pos);

class ClassicalEvaluator final : public Evaluator {
public:
    ClassicalEvaluator();

    int evaluate(const Position& pos) override;
    void reset(const Position&) override;

private:
    struct PawnEntry {
        Key key = 0;
        Score score;
        bool valid = false;
    };

    // Pure cache keyed by the full pawn key, so its size never changes results.
    Score pawn_structure(const Position& pos);

    std::vector<PawnEntry> pawn_cache_;
};

}  // namespace ce
