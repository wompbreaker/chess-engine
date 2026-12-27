/**
 * @file movegen.cpp
 * @brief Pseudo-legal move generation, castling and the legality filter.
 */

#include "movegen.hpp"

#include <utility>

namespace ce
{

namespace
{

constexpr Bitboard PROMOTION_RANK[COLOR_NB] = {rank_bb(LAST_RANK), rank_bb(0)};
// Rank a pawn stands on after a single push from its starting rank.
constexpr Bitboard DOUBLE_PUSH_RANK[COLOR_NB] = {rank_bb(2), rank_bb(LAST_RANK - 2)};
constexpr int CASTLING_RIGHTS[COLOR_NB][2] = {{WHITE_OO, WHITE_OOO}, {BLACK_OO, BLACK_OOO}};
constexpr Square CASTLING_ROOK_FROM[COLOR_NB][2] = {{H1, A1}, {H8, A8}};
constexpr Square CASTLING_KING_TO[COLOR_NB][2] = {{G1, C1}, {G8, C8}};

void add_promotions(MoveList& moves, Square origin, Square target, bool capture)
{
    const MoveFlags base = capture ? PROMO_CAPTURE_KNIGHT : PROMO_KNIGHT;
    for (int i = 0; i < 4; ++i)
    {
        moves.push(encode_move(origin, target, base + i));
    }
}

void generate_pawn_captures_and_promotions(const Position& pos, MoveList& moves, Color us,
                                           Bitboard pawns, Bitboard them_bb)
{
    const Bitboard empty = ~pos.occupied_all();
    // The steps from a capture's target back to its origin.
    int back_left;
    int back_right;
    Bitboard left_caps;
    Bitboard right_caps;
    Bitboard pushed;
    if (us == WHITE)
    {
        back_left = -(FILE_NB - 1);
        back_right = -(FILE_NB + 1);
        left_caps = north_west(pawns) & them_bb;
        right_caps = north_east(pawns) & them_bb;
        pushed = north(pawns) & empty;
    }
    else
    {
        back_left = FILE_NB + 1;
        back_right = FILE_NB - 1;
        left_caps = south_west(pawns) & them_bb;
        right_caps = south_east(pawns) & them_bb;
        pushed = south(pawns) & empty;
    }

    const Bitboard promotion_rank = PROMOTION_RANK[us];
    const std::pair<Bitboard, int> groups[2] = {{left_caps, back_left}, {right_caps, back_right}};
    for (const auto& [targets, delta] : groups)
    {
        Bitboard promos = targets & promotion_rank;
        Bitboard plain = targets & ~promotion_rank;
        while (promos)
        {
            const Square target = pop_lsb(promos);
            add_promotions(moves, target + delta, target, true);
        }
        while (plain)
        {
            const Square target = pop_lsb(plain);
            moves.push(encode_move(target + delta, target, CAPTURE));
        }
    }

    if (pos.ep_square() != NO_SQUARE)
    {
        const Square ep = pos.ep_square();
        Bitboard attackers = TABLES.pawn[us ^ 1][ep] & pawns;
        while (attackers)
        {
            moves.push(encode_move(pop_lsb(attackers), ep, EP_CAPTURE));
        }
    }

    Bitboard promotions = pushed & promotion_rank;
    while (promotions)
    {
        const Square target = pop_lsb(promotions);
        add_promotions(moves, target - pawn_push(us), target, false);
    }
}

void generate_pawn_quiet_moves(const Position& pos, MoveList& moves, Color us, Bitboard pawns)
{
    const Bitboard empty = ~pos.occupied_all();
    const Bitboard pushed = pawn_pushes_bb(us, pawns) & empty;
    const int back = -pawn_push(us);

    Bitboard quiet_pushes = pushed & ~PROMOTION_RANK[us];
    const Bitboard stepped = pushed & DOUBLE_PUSH_RANK[us];
    Bitboard doubles = pawn_pushes_bb(us, stepped) & empty;

    while (quiet_pushes)
    {
        const Square target = pop_lsb(quiet_pushes);
        moves.push(encode_move(target + back, target));
    }
    while (doubles)
    {
        const Square target = pop_lsb(doubles);
        moves.push(encode_move(target + 2 * back, target, DOUBLE_PUSH));
    }
}

void generate_pawn_moves(const Position& pos, MoveList& moves, bool captures_only)
{
    const Color us = pos.side_to_move();
    const Bitboard pawns = pos.pieces(us, PAWN);
    if (!pawns)
    {
        return;
    }
    generate_pawn_captures_and_promotions(pos, moves, us, pawns, pos.occupied(us ^ 1));
    if (!captures_only)
    {
        generate_pawn_quiet_moves(pos, moves, us, pawns);
    }
}

void add_piece_moves(MoveList& moves, Square origin, Bitboard targets, Bitboard them_bb)
{
    while (targets)
    {
        const Square target = pop_lsb(targets);
        const bool capture = square_bb(target) & them_bb;
        moves.push(encode_move(origin, target, capture ? CAPTURE : QUIET));
    }
}

void generate_piece_moves(const Position& pos, MoveList& moves, Bitboard allowed)
{
    const Color us = pos.side_to_move();
    const Bitboard occupied = pos.occupied_all();
    const Bitboard them_bb = pos.occupied(us ^ 1);

    for (PieceType type : {KNIGHT, BISHOP, ROOK, QUEEN})
    {
        Bitboard bb = pos.pieces(us, type);
        while (bb)
        {
            const Square origin = pop_lsb(bb);
            add_piece_moves(moves, origin, attacks_of(type, origin, occupied) & allowed, them_bb);
        }
    }
    const Square king = pos.king_square(us);
    add_piece_moves(moves, king, TABLES.king[king] & allowed, them_bb);
}

void generate_castling(const Position& pos, MoveList& moves)
{
    const Color us = pos.side_to_move();
    const Color them = us ^ 1;
    if (!(pos.castling_rights() & (CASTLING_RIGHTS[us][0] | CASTLING_RIGHTS[us][1])))
    {
        return;
    }
    const Square king = pos.king_square(us);
    if (pos.is_attacked_by(king, them))
    {
        return;
    }

    for (int index = 0; index < 2; ++index)
    {
        if (!(pos.castling_rights() & CASTLING_RIGHTS[us][index]))
        {
            continue;
        }
        const Square rook = CASTLING_ROOK_FROM[us][index];
        // Every square between king and rook must be empty, including b1/b8.
        if (TABLES.between[king][rook] & pos.occupied_all())
        {
            continue;
        }
        const Square king_to = CASTLING_KING_TO[us][index];

        Bitboard transit = TABLES.between[king][king_to] | square_bb(king_to);
        bool attacked = false;
        while (transit)
        {
            if (pos.is_attacked_by(pop_lsb(transit), them))
            {
                attacked = true;
                break;
            }
        }
        if (attacked)
        {
            continue;
        }
        moves.push(encode_move(king, king_to, index == 0 ? KING_CASTLE : QUEEN_CASTLE));
    }
}

}  // namespace

void generate_pseudo_legal(const Position& pos, MoveList& moves)
{
    moves.clear();
    generate_pawn_moves(pos, moves, false);
    generate_piece_moves(pos, moves, ~pos.occupied(pos.side_to_move()));
    generate_castling(pos, moves);
}

void generate_pseudo_legal_captures(const Position& pos, MoveList& moves)
{
    moves.clear();
    generate_pawn_moves(pos, moves, true);
    generate_piece_moves(pos, moves, pos.occupied(pos.side_to_move() ^ 1));
}

std::vector<Move> generate_legal(Position& pos)
{
    MoveList pseudo;
    generate_pseudo_legal(pos, pseudo);
    std::vector<Move> legal;
    for (const Move move : pseudo)
    {
        pos.make_move(move);
        if (!pos.left_king_in_check())
        {
            legal.push_back(move);
        }
        pos.unmake_move();
    }
    return legal;
}

Move move_from_uci(Position& pos, const std::string& text)
{
    for (const Move move : generate_legal(pos))
    {
        if (move_to_uci(move) == text)
        {
            return move;
        }
    }
    throw FenError("illegal or malformed move '" + text + "' in position '" + pos.fen() + "'");
}

}  // namespace ce
