#include "movegen.hpp"

namespace ce
{

namespace
{

constexpr Bitboard PROMOTION_RANK[2] = {rank_bb(7), rank_bb(0)};
// Rank a pawn stands on after a single push from its starting rank.
constexpr Bitboard DOUBLE_PUSH_RANK[2] = {rank_bb(2), rank_bb(5)};
constexpr int CASTLING_RIGHTS[2][2] = {{WHITE_OO, WHITE_OOO}, {BLACK_OO, BLACK_OOO}};
constexpr Square CASTLING_ROOK_FROM[2][2] = {{H1, A1}, {H8, A8}};
constexpr Square CASTLING_KING_TO[2][2] = {{G1, C1}, {G8, C8}};

void add_promotions(MoveList& moves, Square origin, Square target, bool capture)
{
    const int base = capture ? PROMO_CAPTURE_KNIGHT : PROMO_KNIGHT;
    for (int i = 0; i < 4; ++i)
    {
        moves.push(make_move(origin, target, base + i));
    }
}

void generate_pawn_captures_and_promotions(const Position& pos, MoveList& moves, Color us,
                                           Bitboard pawns, Bitboard them_bb)
{
    const Bitboard empty = ~pos.occupied_all();
    int back_left, back_right;
    Bitboard left_caps, right_caps, pushed;
    if (us == WHITE)
    {
        back_left = -7;
        back_right = -9;
        left_caps = north_west(pawns) & them_bb;
        right_caps = north_east(pawns) & them_bb;
        pushed = north(pawns) & empty;
    }
    else
    {
        back_left = 9;
        back_right = 7;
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
            moves.push(make_move(target + delta, target, CAPTURE));
        }
    }

    if (pos.ep_square() != NO_SQUARE)
    {
        const Square ep = pos.ep_square();
        Bitboard attackers = TABLES.pawn[us ^ 1][ep] & pawns;
        while (attackers)
        {
            moves.push(make_move(pop_lsb(attackers), ep, EP_CAPTURE));
        }
    }

    Bitboard promotions = pushed & promotion_rank;
    while (promotions)
    {
        const Square target = pop_lsb(promotions);
        add_promotions(moves, target + (us == WHITE ? -8 : 8), target, false);
    }
}

void generate_pawn_quiet_moves(const Position& pos, MoveList& moves, Color us, Bitboard pawns)
{
    const Bitboard empty = ~pos.occupied_all();
    const Bitboard pushed = (us == WHITE ? north(pawns) : south(pawns)) & empty;
    const int back = us == WHITE ? -8 : 8;

    Bitboard quiet_pushes = pushed & ~PROMOTION_RANK[us];
    const Bitboard stepped = pushed & DOUBLE_PUSH_RANK[us];
    Bitboard doubles = (us == WHITE ? north(stepped) : south(stepped)) & empty;

    while (quiet_pushes)
    {
        const Square target = pop_lsb(quiet_pushes);
        moves.push(make_move(target + back, target));
    }
    while (doubles)
    {
        const Square target = pop_lsb(doubles);
        moves.push(make_move(target + 2 * back, target, DOUBLE_PUSH));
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
        const Square target = lsb(targets);
        const Bitboard low = square_bb(target);
        targets ^= low;
        moves.push(make_move(origin, target, (low & them_bb) ? CAPTURE : QUIET));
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
        moves.push(make_move(king, king_to, index == 0 ? KING_CASTLE : QUEEN_CASTLE));
    }
}

}  // namespace

void generate_pseudo_legal(const Position& pos, MoveList& moves)
{
    moves.size = 0;
    generate_pawn_moves(pos, moves, false);
    generate_piece_moves(pos, moves, ~pos.occupied(pos.side_to_move()));
    generate_castling(pos, moves);
}

void generate_pseudo_legal_captures(const Position& pos, MoveList& moves)
{
    moves.size = 0;
    generate_pawn_moves(pos, moves, true);
    generate_piece_moves(pos, moves, pos.occupied(pos.side_to_move() ^ 1));
}

std::vector<Move> generate_legal(Position& pos)
{
    const Color us = pos.side_to_move();
    MoveList pseudo;
    generate_pseudo_legal(pos, pseudo);
    std::vector<Move> legal;
    for (const Move move : pseudo)
    {
        pos.make_move(move);
        if (!pos.is_attacked_by(pos.king_square(us), us ^ 1))
        {
            legal.push_back(move);
        }
        pos.unmake_move();
    }
    return legal;
}

bool has_legal_moves(Position& pos)
{
    const Color us = pos.side_to_move();
    MoveList pseudo;
    generate_pseudo_legal(pos, pseudo);
    for (const Move move : pseudo)
    {
        pos.make_move(move);
        const bool safe = !pos.is_attacked_by(pos.king_square(us), us ^ 1);
        pos.unmake_move();
        if (safe)
        {
            return true;
        }
    }
    return false;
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
