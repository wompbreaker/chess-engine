#include "eval/classical.hpp"

#include <algorithm>
#include <cstdlib>
#include <iterator>
#include <span>

#include "eval/weights.hpp"

namespace ce {

namespace {

// Entries kept by the pawn cache. A pure cache, so this only affects speed.
constexpr std::size_t PAWN_CACHE_SIZE = 1 << 16;

std::span<const Score> mobility_table(PieceType type) {
    switch (type) {
        case KNIGHT: return weights::KNIGHT_MOBILITY;
        case BISHOP: return weights::BISHOP_MOBILITY;
        case ROOK: return weights::ROOK_MOBILITY;
        case QUEEN: return weights::QUEEN_MOBILITY;
        default: return {};
    }
}

void add(Score& total, const Score& term) {
    total.mg += term.mg;
    total.eg += term.eg;
}

bool is_outpost(const Position& pos, Color us, Square square, Bitboard our_pawn_attacks) {
    const int rank = relative_rank(us, square);
    if (rank < 3 || rank > 5) return false;
    if (!((our_pawn_attacks >> square) & 1)) return false;
    const Bitboard ahead = TABLES.forward_ranks[us][square] & TABLES.adjacent_files[square & 7];
    return !(ahead & pos.pieces(us ^ 1, PAWN));
}

Score rook_file(const Position& pos, Color us, Square square) {
    const Bitboard file = file_bb(square & 7);
    if (!(file & pos.pieces(us, PAWN))) {
        if (!(file & pos.pieces(us ^ 1, PAWN))) return weights::ROOK_OPEN_FILE;
        return weights::ROOK_SEMI_OPEN_FILE;
    }
    return {};
}

// Material, piece-square, mobility and piece bonuses for one side. Returns the phase.
int evaluate_pieces(const Position& pos, Color us, Score& total) {
    const Color them = us ^ 1;
    const Bitboard occupied = pos.occupied_all();
    const int flip = us == WHITE ? 0 : 56;
    int phase = 0;

    // Squares attacked by enemy pawns are not real mobility.
    const Bitboard their_pawn_attacks = pawn_attacks_bb(them, pos.pieces(them, PAWN));
    const Bitboard mobility_area = ~(pos.occupied(us) | their_pawn_attacks);
    const Bitboard our_pawn_attacks = pawn_attacks_bb(us, pos.pieces(us, PAWN));

    for (PieceType type = PAWN; type < PIECE_TYPE_NB; ++type) {
        Bitboard bb = pos.pieces(us, type);
        const auto mobility = mobility_table(type);
        while (bb) {
            const Square square = pop_lsb(bb);
            phase += weights::PHASE_WEIGHT[type];
            add(total, weights::PIECE_VALUE[type]);
            add(total, weights::PSQT[type][square ^ flip]);

            if (!mobility.empty()) {
                const int count = popcount(attacks_of(type, square, occupied) & mobility_area);
                add(total, mobility[std::min<std::size_t>(count, mobility.size() - 1)]);
            }

            if ((type == KNIGHT || type == BISHOP) &&
                is_outpost(pos, us, square, our_pawn_attacks)) {
                add(total, type == KNIGHT ? weights::KNIGHT_OUTPOST : weights::BISHOP_OUTPOST);
            }

            if (type == ROOK) {
                add(total, rook_file(pos, us, square));
                if (relative_rank(us, square) == 6) add(total, weights::ROOK_ON_SEVENTH);
            }
        }
    }
    if (popcount(pos.pieces(us, BISHOP)) >= 2) add(total, weights::BISHOP_PAIR);
    return phase;
}

Score pawns_for(const Position& pos, Color us) {
    const Color them = us ^ 1;
    const Bitboard pawns = pos.pieces(us, PAWN);
    const Bitboard their_pawns = pos.pieces(them, PAWN);
    const Bitboard their_pawn_attacks = pawn_attacks_bb(them, their_pawns);
    const Bitboard our_pawn_attacks = pawn_attacks_bb(us, pawns);
    const int forward = us == WHITE ? 8 : -8;

    Score total;
    Bitboard bb = pawns;
    while (bb) {
        const Square square = pop_lsb(bb);
        const Bitboard adjacent = TABLES.adjacent_files[square & 7];

        if (!(pawns & adjacent)) {
            add(total, weights::ISOLATED_PAWN);
        } else {
            // Backward: no friendly pawn on an adjacent file can defend this one, and an
            // enemy pawn covers the square it would advance to.
            const Bitboard support = pawns & adjacent & ~TABLES.forward_ranks[us][square];
            if (!support && ((their_pawn_attacks >> (square + forward)) & 1)) {
                add(total, weights::BACKWARD_PAWN);
            }
        }

        if (TABLES.forward_file[us][square] & pawns) add(total, weights::DOUBLED_PAWN);

        if (!(TABLES.passed_pawn_mask[us][square] & their_pawns)) {
            add(total, weights::PASSED_PAWN[relative_rank(us, square)]);
            if ((our_pawn_attacks >> square) & 1) add(total, weights::PROTECTED_PASSER);
        }
    }
    return total;
}

int pawn_shield(const Position& pos, Color us, Square king) {
    const Bitboard pawns = pos.pieces(us, PAWN);
    const Bitboard their_pawns = pos.pieces(us ^ 1, PAWN);
    const int king_file = king & 7;
    const int king_rank = relative_rank(us, king);

    int midgame = 0;
    for (int file = std::max(0, king_file - 1); file <= std::min(7, king_file + 1); ++file) {
        Bitboard file_pawns = pawns & file_bb(file);
        if (!file_pawns) {
            midgame += weights::KING_SHIELD_MISSING.mg;
            if (!(their_pawns & file_bb(file))) midgame += weights::KING_OPEN_FILE.mg;
            continue;
        }
        // Distance from the king to its nearest pawn ahead on this file.
        int nearest = 8;
        while (file_pawns) {
            const int rank = relative_rank(us, pop_lsb(file_pawns));
            if (rank > king_rank) nearest = std::min(nearest, rank);
        }
        if (nearest == 8) {
            midgame += weights::KING_SHIELD_MISSING.mg;
            continue;
        }
        const int distance = nearest - king_rank;
        if (distance == 2) {
            midgame += weights::KING_SHIELD_ADVANCED.mg;
        } else if (distance >= 3) {
            midgame += weights::KING_SHIELD_MISSING.mg;
        }
    }
    return midgame;
}

// Division rounding towards negative infinity.
constexpr int floor_div(int a, int b) {
    const int q = a / b;
    return (a % b != 0 && ((a < 0) != (b < 0))) ? q - 1 : q;
}

int king_attackers(const Position& pos, Color them, Square king) {
    const Bitboard zone = TABLES.king_zone[king];
    const Bitboard occupied = pos.occupied_all();
    int weight = 0;
    int attackers = 0;
    for (PieceType type : {KNIGHT, BISHOP, ROOK, QUEEN}) {
        Bitboard bb = pos.pieces(them, type);
        while (bb) {
            const int hits = popcount(attacks_of(type, pop_lsb(bb), occupied) & zone);
            if (hits) {
                ++attackers;
                weight += weights::KING_ATTACKER_WEIGHT[type] * hits;
            }
        }
    }
    if (attackers < 2) return 0;  // a single attacker is never a real threat
    constexpr int last = static_cast<int>(std::size(weights::KING_ATTACK_SCALE)) - 1;
    const int scale = weights::KING_ATTACK_SCALE[std::min(attackers, last)];
    return floor_div(floor_div(-(weight * scale), 100), 8);
}

// Truncates toward zero so a position and its colour mirror score exactly opposite.
int taper(int midgame, int endgame, int phase) {
    const int total = midgame * phase + endgame * (weights::TOTAL_PHASE - phase);
    const int magnitude = std::abs(total) / weights::TOTAL_PHASE;
    return total >= 0 ? magnitude : -magnitude;
}

}  // namespace

bool is_insufficient_material(const Position& pos) {
    if (pos.pieces(WHITE, PAWN) | pos.pieces(BLACK, PAWN) | pos.pieces(WHITE, ROOK) |
        pos.pieces(BLACK, ROOK) | pos.pieces(WHITE, QUEEN) | pos.pieces(BLACK, QUEEN)) {
        return false;
    }
    const int white_knights = popcount(pos.pieces(WHITE, KNIGHT));
    const int black_knights = popcount(pos.pieces(BLACK, KNIGHT));
    const int white_minors = white_knights + popcount(pos.pieces(WHITE, BISHOP));
    const int black_minors = black_knights + popcount(pos.pieces(BLACK, BISHOP));
    if (white_minors <= 1 && black_minors <= 1) return true;
    // Two knights alone cannot force mate against a bare king.
    if (white_minors == 2 && white_knights == 2 && black_minors == 0) return true;
    return black_minors == 2 && black_knights == 2 && white_minors == 0;
}

ClassicalEvaluator::ClassicalEvaluator() : pawn_cache_(PAWN_CACHE_SIZE) {}

void ClassicalEvaluator::reset(const Position&) {
    std::fill(pawn_cache_.begin(), pawn_cache_.end(), PawnEntry{});
}

Score ClassicalEvaluator::pawn_structure(const Position& pos) {
    PawnEntry& entry = pawn_cache_[pos.pawn_key() & (PAWN_CACHE_SIZE - 1)];
    if (entry.valid && entry.key == pos.pawn_key()) return entry.score;

    const Score white = pawns_for(pos, WHITE);
    const Score black = pawns_for(pos, BLACK);
    entry = {pos.pawn_key(), {white.mg - black.mg, white.eg - black.eg}, true};
    return entry.score;
}

int ClassicalEvaluator::evaluate(const Position& pos) {
    if (is_insufficient_material(pos)) return 0;

    int midgame = 0;
    int endgame = 0;
    int phase = 0;
    for (Color color : {WHITE, BLACK}) {
        const int sign = color == WHITE ? 1 : -1;
        Score pieces;
        phase += evaluate_pieces(pos, color, pieces);
        midgame += sign * pieces.mg;
        endgame += sign * pieces.eg;

        const int shield = pawn_shield(pos, color, pos.king_square(color));
        midgame += sign * (shield + king_attackers(pos, color ^ 1, pos.king_square(color)));
    }

    const Score pawns = pawn_structure(pos);
    midgame += pawns.mg;
    endgame += pawns.eg;

    phase = std::min(phase, weights::TOTAL_PHASE);
    const int score = taper(midgame, endgame, phase);
    return (pos.side_to_move() == WHITE ? score : -score) + weights::TEMPO;
}

}  // namespace ce
