/**
 * @file classical.cpp
 * @brief Mobility, pawn structure, king safety and the tapered total.
 */

#include "eval/classical.hpp"

#include <algorithm>
#include <iterator>

#include "eval/weights.hpp"

namespace ce
{

namespace
{

// Entries kept by the pawn cache. A pure cache, so this only affects speed.
constexpr std::size_t PAWN_CACHE_SIZE = 1 << 16;

// Ranks as relative_rank counts them, so 0 is a side's own back rank.
constexpr int FIRST_OUTPOST_RANK = 3;
constexpr int LAST_OUTPOST_RANK = 5;
constexpr int SEVENTH_RANK = 6;

bool is_outpost(const Position& pos, Color us, Square square, Bitboard our_pawn_attacks)
{
    const int rank = relative_rank(us, square);
    if (rank < FIRST_OUTPOST_RANK || rank > LAST_OUTPOST_RANK)
    {
        return false;
    }
    if (!(our_pawn_attacks & square_bb(square)))
    {
        return false;
    }
    const Bitboard ahead =
        TABLES.forward_ranks[us][square] & TABLES.adjacent_files[file_of(square)];
    return !(ahead & pos.pieces(us ^ 1, PAWN));
}

Score rook_file(const Position& pos, Color us, Square square)
{
    const Bitboard file = file_bb(file_of(square));
    if (!(file & pos.pieces(us, PAWN)))
    {
        if (!(file & pos.pieces(us ^ 1, PAWN)))
        {
            return weights::ROOK_OPEN_FILE;
        }
        return weights::ROOK_SEMI_OPEN_FILE;
    }
    return {};
}

// Mobility and piece bonuses for one side, and how hard it presses the enemy king. Material and
// piece-square values are not included: Position keeps those.
struct PieceTerms
{
    Score score;
    int king_attackers = 0;
    int king_attack_weight = 0;
};

template <PieceType TYPE, std::size_t N>
void evaluate_type(const Position& pos, Color us, Bitboard mobility_area, Bitboard our_pawn_attacks,
                   const Score (&mobility)[N], PieceTerms& terms)
{
    const Bitboard occupied = pos.occupied_all();
    const Bitboard king_zone = TABLES.king_zone[pos.king_square(us ^ 1)];

    Bitboard bb = pos.pieces(us, TYPE);
    while (bb)
    {
        const Square square = pop_lsb(bb);
        const Bitboard attacks = attacks_of(TYPE, square, occupied);
        const auto count = static_cast<std::size_t>(popcount(attacks & mobility_area));
        terms.score += mobility[std::min(count, N - 1)];
        if (const int hits = popcount(attacks & king_zone))
        {
            ++terms.king_attackers;
            terms.king_attack_weight += weights::KING_ATTACKER_WEIGHT[TYPE] * hits;
        }

        if constexpr (TYPE == KNIGHT || TYPE == BISHOP)
        {
            if (is_outpost(pos, us, square, our_pawn_attacks))
            {
                terms.score += TYPE == KNIGHT ? weights::KNIGHT_OUTPOST : weights::BISHOP_OUTPOST;
            }
        }
        if constexpr (TYPE == ROOK)
        {
            terms.score += rook_file(pos, us, square);
            if (relative_rank(us, square) == SEVENTH_RANK)
            {
                terms.score += weights::ROOK_ON_SEVENTH;
            }
        }
    }
}

PieceTerms evaluate_pieces(const Position& pos, Color us)
{
    const Color them = us ^ 1;
    // Squares attacked by enemy pawns are not real mobility.
    const Bitboard their_pawn_attacks = pawn_attacks_bb(them, pos.pieces(them, PAWN));
    const Bitboard area = ~(pos.occupied(us) | their_pawn_attacks);
    const Bitboard our_pawn_attacks = pawn_attacks_bb(us, pos.pieces(us, PAWN));

    PieceTerms terms;
    evaluate_type<KNIGHT>(pos, us, area, our_pawn_attacks, weights::KNIGHT_MOBILITY, terms);
    evaluate_type<BISHOP>(pos, us, area, our_pawn_attacks, weights::BISHOP_MOBILITY, terms);
    evaluate_type<ROOK>(pos, us, area, our_pawn_attacks, weights::ROOK_MOBILITY, terms);
    evaluate_type<QUEEN>(pos, us, area, our_pawn_attacks, weights::QUEEN_MOBILITY, terms);
    if (popcount(pos.pieces(us, BISHOP)) >= 2)
    {
        terms.score += weights::BISHOP_PAIR;
    }
    return terms;
}

Score pawns_for(const Position& pos, Color us)
{
    const Color them = us ^ 1;
    const Bitboard pawns = pos.pieces(us, PAWN);
    const Bitboard their_pawns = pos.pieces(them, PAWN);
    const Bitboard their_pawn_attacks = pawn_attacks_bb(them, their_pawns);
    const Bitboard our_pawn_attacks = pawn_attacks_bb(us, pawns);
    const int forward = pawn_push(us);

    Score total;
    Bitboard bb = pawns;
    while (bb)
    {
        const Square square = pop_lsb(bb);
        const Bitboard adjacent = TABLES.adjacent_files[file_of(square)];

        if (!(pawns & adjacent))
        {
            total += weights::ISOLATED_PAWN;
        }
        else
        {
            // Backward: no friendly pawn on an adjacent file can defend this one, and an
            // enemy pawn covers the square it would advance to.
            const Bitboard support = pawns & adjacent & ~TABLES.forward_ranks[us][square];
            if (!support && (their_pawn_attacks & square_bb(square + forward)))
            {
                total += weights::BACKWARD_PAWN;
            }
        }

        if (TABLES.forward_file[us][square] & pawns)
        {
            total += weights::DOUBLED_PAWN;
        }

        if (!(TABLES.passed_pawn_mask[us][square] & their_pawns))
        {
            total += weights::PASSED_PAWN[relative_rank(us, square)];
            if (our_pawn_attacks & square_bb(square))
            {
                total += weights::PROTECTED_PASSER;
            }
        }
    }
    return total;
}

int pawn_shield(const Position& pos, Color us, Square king)
{
    const Bitboard pawns = pos.pieces(us, PAWN);
    const Bitboard their_pawns = pos.pieces(us ^ 1, PAWN);
    const int king_file = file_of(king);
    const int king_rank = relative_rank(us, king);

    int midgame = 0;
    for (int file = std::max(0, king_file - 1); file <= std::min(FILE_NB - 1, king_file + 1);
         ++file)
    {
        Bitboard file_pawns = pawns & file_bb(file);
        if (!file_pawns)
        {
            midgame += weights::KING_SHIELD_MISSING.mg();
            if (!(their_pawns & file_bb(file)))
            {
                midgame += weights::KING_OPEN_FILE.mg();
            }
            continue;
        }
        // Distance from the king to its nearest pawn ahead on this file.
        int nearest = RANK_NB;  // past the board: no pawn ahead
        while (file_pawns)
        {
            const int rank = relative_rank(us, pop_lsb(file_pawns));
            if (rank > king_rank)
            {
                nearest = std::min(nearest, rank);
            }
        }
        if (nearest == RANK_NB)
        {
            midgame += weights::KING_SHIELD_MISSING.mg();
            continue;
        }
        const int distance = nearest - king_rank;
        if (distance == 2)
        {
            midgame += weights::KING_SHIELD_ADVANCED.mg();
        }
        else if (distance >= 3)
        {
            midgame += weights::KING_SHIELD_MISSING.mg();
        }
    }
    return midgame;
}

// Division rounding towards negative infinity.
constexpr int floor_div(int a, int b)
{
    const int q = a / b;
    return (a % b != 0 && ((a < 0) != (b < 0))) ? q - 1 : q;
}

// The midgame cost of being attacked, never positive.
int king_danger(const PieceTerms& attacker)
{
    if (attacker.king_attackers < 2)
    {
        return 0;  // a single attacker is never a real threat
    }
    constexpr int last = static_cast<int>(std::size(weights::KING_ATTACK_SCALE)) - 1;
    const int scale = weights::KING_ATTACK_SCALE[std::min(attacker.king_attackers, last)];
    return floor_div(floor_div(-(attacker.king_attack_weight * scale), 100), 8);
}

// The division truncates toward zero, so a position and its colour mirror score exactly opposite.
int taper(int midgame, int endgame, int phase)
{
    const int total = midgame * phase + endgame * (weights::TOTAL_PHASE - phase);
    return total / weights::TOTAL_PHASE;
}

}  // namespace

bool is_insufficient_material(const Position& pos)
{
    if (pos.pieces(WHITE, PAWN) | pos.pieces(BLACK, PAWN) | pos.pieces(WHITE, ROOK) |
        pos.pieces(BLACK, ROOK) | pos.pieces(WHITE, QUEEN) | pos.pieces(BLACK, QUEEN))
    {
        return false;
    }
    const int white_knights = popcount(pos.pieces(WHITE, KNIGHT));
    const int black_knights = popcount(pos.pieces(BLACK, KNIGHT));
    const int white_minors = white_knights + popcount(pos.pieces(WHITE, BISHOP));
    const int black_minors = black_knights + popcount(pos.pieces(BLACK, BISHOP));
    if (white_minors <= 1 && black_minors <= 1)
    {
        return true;
    }
    // Two knights alone cannot force mate against a bare king.
    if (white_minors == 2 && white_knights == 2 && black_minors == 0)
    {
        return true;
    }
    return black_minors == 2 && black_knights == 2 && white_minors == 0;
}

ClassicalEvaluator::ClassicalEvaluator() : pawn_cache_(PAWN_CACHE_SIZE) {}

void ClassicalEvaluator::reset(const Position&)
{
    std::fill(pawn_cache_.begin(), pawn_cache_.end(), PawnEntry{});
}

Score ClassicalEvaluator::pawn_structure(const Position& pos)
{
    PawnEntry& entry = pawn_cache_[pos.pawn_key() & (PAWN_CACHE_SIZE - 1)];
    if (entry.valid && entry.key == pos.pawn_key())
    {
        return entry.score;
    }

    entry = {pos.pawn_key(), pawns_for(pos, WHITE) - pawns_for(pos, BLACK), true};
    return entry.score;
}

int ClassicalEvaluator::evaluate(const Position& pos)
{
    if (is_insufficient_material(pos))
    {
        return 0;
    }

    const PieceTerms white = evaluate_pieces(pos, WHITE);
    const PieceTerms black = evaluate_pieces(pos, BLACK);
    const Score total = pos.placement() + white.score - black.score + pawn_structure(pos);

    const int white_king = pawn_shield(pos, WHITE, pos.king_square(WHITE)) + king_danger(black);
    const int black_king = pawn_shield(pos, BLACK, pos.king_square(BLACK)) + king_danger(white);

    const int phase = std::min(pos.phase(), weights::TOTAL_PHASE);
    const int score = taper(total.mg() + white_king - black_king, total.eg(), phase);
    return (pos.side_to_move() == WHITE ? score : -score) + weights::TEMPO;
}

}  // namespace ce
