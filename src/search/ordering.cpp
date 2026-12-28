/**
 * @file ordering.cpp
 * @brief Static exchange evaluation, move scoring and the move picker.
 */

#include "search/ordering.hpp"

#include <algorithm>
#include <cstdlib>

namespace ce
{

namespace
{

constexpr int TT_MOVE_SCORE = 1 << 24;
constexpr int PROMOTION_SCORE = 1 << 23;
constexpr int GOOD_CAPTURE = 1 << 22;
constexpr int KILLER = 1 << 21;
constexpr int BAD_CAPTURE = -(1 << 22);
// Captures are ranked by the victim first; the capturing piece decides between equal victims.
constexpr int VICTIM_WEIGHT = 16;
// Each history score stays within this distance of zero.
constexpr int HISTORY_MAX = 1 << 14;
// A cutoff counts for this much times the depth squared, up to the limit.
constexpr int HISTORY_BONUS_FACTOR = 16;
constexpr int HISTORY_BONUS_MAX = 1200;
// The same for continuation history. It is updated much less often, so each result counts for more.
constexpr int CONTINUATION_BONUS_FACTOR = 256;
constexpr int CONTINUATION_BONUS_MAX = 8000;

// A picker entry: score, reversed index, whether to check the exchange, move.
constexpr int ENTRY_SCORE_SHIFT = 32;
constexpr int ENTRY_INDEX_SHIFT = 17;
constexpr std::uint64_t ENTRY_CHECK_EXCHANGE = 1 << 16;
constexpr std::uint64_t ENTRY_MOVE_MASK = 0xFFFF;
constexpr int ENTRY_SCORE_OFFSET = 1 << 30;  // keeps scores positive

int history_index(Move move) { return move_origin(move) * SQUARE_NB + move_target(move); }

int piece_square(Piece piece, Square square) { return piece * SQUARE_NB + square; }

int continuation_index(const Position& pos, Move move)
{
    return piece_square(pos.piece_on(move_origin(move)), move_target(move));
}

// Adds the bonus or penalty, less a share of the old score that grows with its size. That keeps
// the score in range and lets newer results replace older ones.
template <typename Score>
void update_history(Score& score, int bonus)
{
    score = static_cast<Score>(score + bonus - score * std::abs(bonus) / HISTORY_MAX);
}

// Cheapest piece of `side` still able to capture on `target`, recomputed against the
// current occupancy so x-ray attackers are picked up.
bool least_valuable_attacker(const Position& pos, Square target, Color side, Bitboard occupied,
                             Square& square, PieceType& type)
{
    const auto pick = [&](Bitboard candidates, PieceType piece_type)
    {
        if (!candidates)
        {
            return false;
        }
        square = lsb(candidates);
        type = piece_type;
        return true;
    };
    if (pick(TABLES.pawn[side ^ 1][target] & pos.pieces(side, PAWN) & occupied, PAWN))
    {
        return true;
    }
    if (pick(TABLES.knight[target] & pos.pieces(side, KNIGHT) & occupied, KNIGHT))
    {
        return true;
    }
    const Bitboard diagonal = bishop_attacks(target, occupied);
    if (pick(diagonal & pos.pieces(side, BISHOP) & occupied, BISHOP))
    {
        return true;
    }
    const Bitboard straight = rook_attacks(target, occupied);
    if (pick(straight & pos.pieces(side, ROOK) & occupied, ROOK))
    {
        return true;
    }
    if (pick((diagonal | straight) & pos.pieces(side, QUEEN) & occupied, QUEEN))
    {
        return true;
    }
    return pick(TABLES.king[target] & pos.pieces(side, KING) & occupied, KING);
}

}  // namespace

int see(const Position& pos, Move move)
{
    const Square origin = move_origin(move);
    const Square target = move_target(move);

    Bitboard occupied = pos.occupied_all() ^ square_bb(origin);
    int captured_value;
    if (move_flags(move) == EP_CAPTURE)
    {
        captured_value = SEE_VALUE[PAWN];
        occupied ^= square_bb(target - pawn_push(pos.side_to_move()));
    }
    else
    {
        const Piece victim = pos.piece_on(target);
        captured_value = victim == NO_PIECE ? 0 : SEE_VALUE[type_of(victim)];
    }

    // More than the 32 pieces that could take part.
    constexpr int MAX_CAPTURES = 40;
    std::array<int, MAX_CAPTURES> gains{};
    gains[0] = captured_value;
    int on_square = SEE_VALUE[type_of(pos.piece_on(origin))];
    Color side = pos.side_to_move() ^ 1;
    int depth = 0;

    Square square;
    PieceType type;
    while (least_valuable_attacker(pos, target, side, occupied, square, type))
    {
        occupied ^= square_bb(square);
        ++depth;
        gains[depth] = on_square - gains[depth - 1];
        on_square = SEE_VALUE[type];
        side ^= 1;
        // Once this side cannot come out ahead even by winning the piece, it stops.
        if (std::max(-gains[depth - 1], gains[depth]) < 0)
        {
            break;
        }
    }

    while (depth > 0)
    {
        gains[depth - 1] = -std::max(-gains[depth - 1], gains[depth]);
        --depth;
    }
    return gains[0];
}

void OrderingTables::clear()
{
    for (auto& pair : killers_)
    {
        pair = {MOVE_NONE, MOVE_NONE};
    }
    for (auto& table : history_)
    {
        table.fill(0);
    }
    for (auto& table : continuation_)
    {
        table.fill(0);
    }
}

OrderingTables::Continuations OrderingTables::continuations(const Position& pos)
{
    constexpr int NONE = NO_PIECE * SQUARE_NB;
    Continuations result = {NONE, NONE};
    const auto& history = pos.history();
    const std::size_t count = history.size();
    if (count < 1 || history[count - 1].move == MOVE_NONE)
    {
        return result;
    }
    const UndoInfo& last = history[count - 1];
    const Square last_target = move_target(last.move);
    result[0] = piece_square(pos.piece_on(last_target), last_target);

    if (count < 2 || history[count - 2].move == MOVE_NONE)
    {
        return result;
    }
    // The last move may have captured the piece that made the move before it.
    const Square target = move_target(history[count - 2].move);
    const Piece piece = target == last_target ? last.captured : pos.piece_on(target);
    result[1] = piece_square(piece, target);
    return result;
}

void OrderingTables::record_cutoff(const Position& pos, Move move, std::span<const Move> failed,
                                   int depth, int ply)
{
    if (ply < MAX_KILLER_PLY)
    {
        auto& killers = killers_[ply];
        if (killers[0] != move)
        {
            killers[1] = killers[0];
            killers[0] = move;
        }
    }
    auto& table = history_[pos.side_to_move()];
    const int bonus = std::min(HISTORY_BONUS_FACTOR * depth * depth, HISTORY_BONUS_MAX);
    update_history(table[history_index(move)], bonus);
    for (const Move other : failed)
    {
        update_history(table[history_index(other)], -bonus);
    }

    const int continuation_bonus =
        std::min(CONTINUATION_BONUS_FACTOR * depth * depth, CONTINUATION_BONUS_MAX);
    for (const int index : continuations(pos))
    {
        ContinuationTable& continuation = continuation_[index];
        update_history(continuation[continuation_index(pos, move)], continuation_bonus);
        for (const Move other : failed)
        {
            update_history(continuation[continuation_index(pos, other)], -continuation_bonus);
        }
    }
}

int OrderingTables::history(const Position& pos, Move move,
                            const Continuations& continuations) const
{
    const int index = continuation_index(pos, move);
    return history_[pos.side_to_move()][history_index(move)] +
           continuation_[continuations[0]][index] + continuation_[continuations[1]][index];
}

MoveScore OrderingTables::score(const Position& pos, Move move, int ply, Move tt_move,
                                const Continuations& continuations) const
{
    if (move == tt_move)
    {
        return {TT_MOVE_SCORE};
    }

    const MoveFlags flags = move_flags(move);
    if (flags & PROMOTION_BIT)
    {
        return {PROMOTION_SCORE + SEE_VALUE[KNIGHT + (flags & PROMOTION_PIECE_MASK)]};
    }

    if (flags & CAPTURE_BIT)
    {
        if (flags == EP_CAPTURE)
        {
            return {GOOD_CAPTURE + SEE_VALUE[PAWN] * VICTIM_WEIGHT};
        }
        const int victim = SEE_VALUE[type_of(pos.piece_on(move_target(move)))];
        const int attacker = SEE_VALUE[type_of(pos.piece_on(move_origin(move)))];
        return {GOOD_CAPTURE + victim * VICTIM_WEIGHT - attacker, victim < attacker};
    }

    if (ply < MAX_KILLER_PLY)
    {
        if (move == killers_[ply][0])
        {
            return {KILLER + 1};
        }
        if (move == killers_[ply][1])
        {
            return {KILLER};
        }
    }
    return {history(pos, move, continuations)};
}

MovePicker::MovePicker(const Position& pos, const OrderingTables& ordering,
                       std::span<const Move> moves, int ply, Move tt_move)
    : pos_(pos)
{
    const auto continuations = OrderingTables::continuations(pos);
    for (const Move move : moves)
    {
        const MoveScore score = ordering.score(pos, move, ply, tt_move, continuations);
        const auto high = static_cast<std::uint64_t>(score.value + ENTRY_SCORE_OFFSET);
        const auto index = static_cast<std::uint64_t>(MoveList::CAPACITY - 1 - count_);
        entries_[count_++] = (high << ENTRY_SCORE_SHIFT) | (index << ENTRY_INDEX_SHIFT) |
                             (score.check_exchange ? ENTRY_CHECK_EXCHANGE : 0) | move;
    }
}

std::uint64_t MovePicker::take_best()
{
    int best = 0;
    std::uint64_t top = entries_[0];
    for (int i = 1; i < count_; ++i)
    {
        const std::uint64_t entry = entries_[i];
        best = entry > top ? i : best;
        top = entry > top ? entry : top;
    }
    entries_[best] = entries_[--count_];
    return top;
}

Move MovePicker::next()
{
    while (count_ > 0)
    {
        const std::uint64_t entry = take_best();
        const Move move = static_cast<Move>(entry & ENTRY_MOVE_MASK);
        if (!(entry & ENTRY_CHECK_EXCHANGE) || see(pos_, move) >= 0)
        {
            return move;
        }
        // It loses material: put it back behind everything else.
        constexpr auto DEMOTION = static_cast<std::uint64_t>(GOOD_CAPTURE - BAD_CAPTURE);
        entries_[count_++] = (entry - (DEMOTION << ENTRY_SCORE_SHIFT)) & ~ENTRY_CHECK_EXCHANGE;
    }
    return MOVE_NONE;
}

Move MovePicker::next_unchecked()
{
    return count_ > 0 ? static_cast<Move>(take_best() & ENTRY_MOVE_MASK) : MOVE_NONE;
}

}  // namespace ce
