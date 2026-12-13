#include "core/search/ordering.hpp"

#include <algorithm>

namespace ce {

namespace {

constexpr int TT_MOVE_SCORE = 1 << 24;
constexpr int PROMOTION_SCORE = 1 << 23;
constexpr int GOOD_CAPTURE = 1 << 22;
constexpr int KILLER = 1 << 21;
constexpr int BAD_CAPTURE = -(1 << 22);
// Keeps the history table from saturating and drowning out newer information.
constexpr int HISTORY_MAX = 1 << 20;

// Cheapest piece of ``side`` still able to capture on ``target``, recomputed against the
// current occupancy so x-ray attackers are picked up.
bool least_valuable_attacker(const Position& pos, Square target, Color side, Bitboard occupied,
                             Square& square, PieceType& type) {
    const auto pick = [&](Bitboard candidates, PieceType piece_type) {
        if (!candidates) return false;
        square = lsb(candidates);
        type = piece_type;
        return true;
    };
    if (pick(TABLES.pawn[side ^ 1][target] & pos.pieces(side, PAWN) & occupied, PAWN)) return true;
    if (pick(TABLES.knight[target] & pos.pieces(side, KNIGHT) & occupied, KNIGHT)) return true;
    const Bitboard diagonal = bishop_attacks(target, occupied);
    if (pick(diagonal & pos.pieces(side, BISHOP) & occupied, BISHOP)) return true;
    const Bitboard straight = rook_attacks(target, occupied);
    if (pick(straight & pos.pieces(side, ROOK) & occupied, ROOK)) return true;
    if (pick((diagonal | straight) & pos.pieces(side, QUEEN) & occupied, QUEEN)) return true;
    return pick(TABLES.king[target] & pos.pieces(side, KING) & occupied, KING);
}

}  // namespace

int see(const Position& pos, Move move) {
    const Square origin = move_origin(move);
    const Square target = move_target(move);

    Bitboard occupied = pos.occupied_all() ^ square_bb(origin);
    int captured_value;
    if (move_flags(move) == EP_CAPTURE) {
        captured_value = SEE_VALUE[PAWN];
        occupied ^= square_bb(pos.side_to_move() == WHITE ? target - 8 : target + 8);
    } else {
        const Piece victim = pos.piece_on(target);
        captured_value = victim == NO_PIECE ? 0 : SEE_VALUE[type_of(victim)];
    }

    // At most 32 pieces can take part, plus the initial capture.
    std::array<int, 40> gains{};
    gains[0] = captured_value;
    int on_square = SEE_VALUE[type_of(pos.piece_on(origin))];
    Color side = pos.side_to_move() ^ 1;
    int depth = 0;

    Square square;
    PieceType type;
    while (least_valuable_attacker(pos, target, side, occupied, square, type)) {
        occupied ^= square_bb(square);
        ++depth;
        gains[depth] = on_square - gains[depth - 1];
        on_square = SEE_VALUE[type];
        side ^= 1;
        // Once this side cannot come out ahead even by winning the piece, it stops.
        if (std::max(-gains[depth - 1], gains[depth]) < 0) break;
    }

    while (depth > 0) {
        gains[depth - 1] = -std::max(-gains[depth - 1], gains[depth]);
        --depth;
    }
    return gains[0];
}

void OrderingTables::clear() {
    for (auto& pair : killers_) pair = {MOVE_NONE, MOVE_NONE};
    for (auto& table : history_) table.fill(0);
}

void OrderingTables::record_cutoff(const Position& pos, Move move, int depth, int ply) {
    if (ply < MAX_KILLER_PLY) {
        auto& killers = killers_[ply];
        if (killers[0] != move) {
            killers[1] = killers[0];
            killers[0] = move;
        }
    }
    auto& table = history_[pos.side_to_move()];
    const int index = move_origin(move) * 64 + move_target(move);
    table[index] += depth * depth;
    if (table[index] > HISTORY_MAX) {
        for (int& value : table) value >>= 1;
    }
}

int OrderingTables::score(const Position& pos, Move move, int ply, Move tt_move) const {
    if (move == tt_move) return TT_MOVE_SCORE;

    const int flags = move_flags(move);
    if (flags & PROMOTION_BIT) return PROMOTION_SCORE + SEE_VALUE[KNIGHT + (flags & 3)];

    if (flags & CAPTURE_BIT) {
        if (flags == EP_CAPTURE) return GOOD_CAPTURE + SEE_VALUE[PAWN] * 16;
        const int victim = SEE_VALUE[type_of(pos.piece_on(move_target(move)))];
        const int attacker = SEE_VALUE[type_of(pos.piece_on(move_origin(move)))];
        const int order = victim * 16 - attacker;
        // Only pay for an exchange evaluation when the capture looks unfavourable.
        if (victim >= attacker || see(pos, move) >= 0) return GOOD_CAPTURE + order;
        return BAD_CAPTURE + order;
    }

    if (ply < MAX_KILLER_PLY) {
        if (move == killers_[ply][0]) return KILLER + 1;
        if (move == killers_[ply][1]) return KILLER;
    }
    return history_[pos.side_to_move()][move_origin(move) * 64 + move_target(move)];
}

}  // namespace ce
