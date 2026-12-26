// Bitboard primitives and geometry tables.
//
// Slider attacks are looked up with magic bitboards. The ray scan that they replaced fills the
// tables and checks them in the tests.
#pragma once

#include <array>
#include <bit>

#include "types.hpp"

namespace ce
{

constexpr Bitboard square_bb(Square square) { return Bitboard{1} << square; }
constexpr int popcount(Bitboard bb) { return std::popcount(bb); }
constexpr Square lsb(Bitboard bb) { return std::countr_zero(bb); }
constexpr Square msb(Bitboard bb) { return 63 - std::countl_zero(bb); }

inline Square pop_lsb(Bitboard& bb)
{
    const Square square = lsb(bb);
    bb &= bb - 1;
    return square;
}

inline constexpr Bitboard FILE_A_BB = 0x0101010101010101ULL;
inline constexpr Bitboard FILE_H_BB = FILE_A_BB << 7;
inline constexpr Bitboard NOT_FILE_A = ~FILE_A_BB;
inline constexpr Bitboard NOT_FILE_H = ~FILE_H_BB;

constexpr Bitboard file_bb(int file) { return FILE_A_BB << file; }
constexpr Bitboard rank_bb(int rank) { return Bitboard{0xFF} << (8 * rank); }

constexpr Bitboard north(Bitboard bb) { return bb << 8; }
constexpr Bitboard south(Bitboard bb) { return bb >> 8; }
constexpr Bitboard east(Bitboard bb) { return (bb & NOT_FILE_H) << 1; }
constexpr Bitboard west(Bitboard bb) { return (bb & NOT_FILE_A) >> 1; }
constexpr Bitboard north_east(Bitboard bb) { return (bb & NOT_FILE_H) << 9; }
constexpr Bitboard north_west(Bitboard bb) { return (bb & NOT_FILE_A) << 7; }
constexpr Bitboard south_east(Bitboard bb) { return (bb & NOT_FILE_H) >> 7; }
constexpr Bitboard south_west(Bitboard bb) { return (bb & NOT_FILE_A) >> 9; }

enum Direction
{
    NORTH,
    NORTH_EAST,
    EAST,
    SOUTH_EAST,
    SOUTH,
    SOUTH_WEST,
    WEST,
    NORTH_WEST
};

struct Tables
{
    std::array<std::array<Bitboard, SQUARE_NB>, 8> ray{};
    std::array<std::array<Bitboard, SQUARE_NB>, SQUARE_NB> between{};
    std::array<Bitboard, SQUARE_NB> knight{};
    std::array<Bitboard, SQUARE_NB> king{};
    std::array<std::array<Bitboard, SQUARE_NB>, COLOR_NB> pawn{};
    std::array<Bitboard, 8> adjacent_files{};
    std::array<std::array<Bitboard, SQUARE_NB>, COLOR_NB> forward_ranks{};
    std::array<std::array<Bitboard, SQUARE_NB>, COLOR_NB> passed_pawn_mask{};
    std::array<std::array<Bitboard, SQUARE_NB>, COLOR_NB> forward_file{};
    std::array<Bitboard, SQUARE_NB> king_zone{};
};

namespace detail
{

constexpr Bitboard step_table_entry(Square square, const int (*steps)[2])
{
    Bitboard bb = 0;
    const int file = square & 7;
    const int rank = square >> 3;
    for (int i = 0; i < 8; ++i)
    {
        const int to_file = file + steps[i][0];
        const int to_rank = rank + steps[i][1];
        if (to_file >= 0 && to_file < 8 && to_rank >= 0 && to_rank < 8)
        {
            bb |= Bitboard{1} << (to_rank * 8 + to_file);
        }
    }
    return bb;
}

constexpr Tables build_tables()
{
    constexpr int direction_steps[8][2] = {{0, 1},  {1, 1},   {1, 0},  {1, -1},
                                           {0, -1}, {-1, -1}, {-1, 0}, {-1, 1}};
    constexpr int knight_steps[8][2] = {{1, 2},   {2, 1},   {2, -1}, {1, -2},
                                        {-1, -2}, {-2, -1}, {-2, 1}, {-1, 2}};
    Tables t{};
    for (int direction = 0; direction < 8; ++direction)
    {
        for (Square square = 0; square < SQUARE_NB; ++square)
        {
            Bitboard bb = 0;
            int file = (square & 7) + direction_steps[direction][0];
            int rank = (square >> 3) + direction_steps[direction][1];
            while (file >= 0 && file < 8 && rank >= 0 && rank < 8)
            {
                bb |= Bitboard{1} << (rank * 8 + file);
                file += direction_steps[direction][0];
                rank += direction_steps[direction][1];
            }
            t.ray[direction][square] = bb;
        }
    }
    for (Square a = 0; a < SQUARE_NB; ++a)
    {
        for (int direction = 0; direction < 8; ++direction)
        {
            const Bitboard ray = t.ray[direction][a];
            Bitboard walk = ray;
            while (walk)
            {
                const Square b = std::countr_zero(walk);
                walk &= walk - 1;
                t.between[a][b] = ray & ~t.ray[direction][b] & ~square_bb(b);
            }
        }
    }
    for (Square square = 0; square < SQUARE_NB; ++square)
    {
        t.knight[square] = step_table_entry(square, knight_steps);
        t.king[square] = step_table_entry(square, direction_steps);
        const Bitboard bb = square_bb(square);
        t.pawn[WHITE][square] = north_east(bb) | north_west(bb);
        t.pawn[BLACK][square] = south_east(bb) | south_west(bb);
        t.king_zone[square] = north(bb) | south(bb) | east(bb) | west(bb) | north_east(bb) |
                              north_west(bb) | south_east(bb) | south_west(bb) | bb;
    }
    for (int file = 0; file < 8; ++file)
    {
        t.adjacent_files[file] =
            (file > 0 ? file_bb(file - 1) : 0) | (file < 7 ? file_bb(file + 1) : 0);
    }
    for (Square square = 0; square < SQUARE_NB; ++square)
    {
        const int rank = square >> 3;
        const int file = square & 7;
        Bitboard white_ahead = 0;
        for (int r = rank + 1; r < 8; ++r)
        {
            white_ahead |= rank_bb(r);
        }
        Bitboard black_ahead = 0;
        for (int r = 0; r < rank; ++r)
        {
            black_ahead |= rank_bb(r);
        }
        t.forward_ranks[WHITE][square] = white_ahead;
        t.forward_ranks[BLACK][square] = black_ahead;
        for (Color color : {WHITE, BLACK})
        {
            const Bitboard ahead = t.forward_ranks[color][square];
            t.passed_pawn_mask[color][square] = ahead & (file_bb(file) | t.adjacent_files[file]);
            t.forward_file[color][square] = ahead & file_bb(file);
        }
    }
    return t;
}

}  // namespace detail

inline constexpr Tables TABLES = detail::build_tables();

namespace ray_scan
{

inline Bitboard ray_attacks(int direction, Square square, Bitboard occupied)
{
    Bitboard attacks = TABLES.ray[direction][square];
    const Bitboard blockers = attacks & occupied;
    if (blockers)
    {
        // Towards higher indices the nearest blocker is the lowest set bit, and vice versa.
        const bool positive = direction == NORTH || direction == NORTH_EAST || direction == EAST ||
                              direction == NORTH_WEST;
        const Square nearest = positive ? lsb(blockers) : msb(blockers);
        attacks &= ~TABLES.ray[direction][nearest];
    }
    return attacks;
}

inline Bitboard rook_attacks(Square square, Bitboard occupied)
{
    return ray_attacks(NORTH, square, occupied) | ray_attacks(EAST, square, occupied) |
           ray_attacks(SOUTH, square, occupied) | ray_attacks(WEST, square, occupied);
}

inline Bitboard bishop_attacks(Square square, Bitboard occupied)
{
    return ray_attacks(NORTH_EAST, square, occupied) | ray_attacks(SOUTH_EAST, square, occupied) |
           ray_attacks(SOUTH_WEST, square, occupied) | ray_attacks(NORTH_WEST, square, occupied);
}

}  // namespace ray_scan

struct Magic
{
    Bitboard mask;  // the squares where a blocker matters
    Bitboard factor;
    const Bitboard* attacks;
    int shift;

    Bitboard lookup(Bitboard occupied) const
    {
        return attacks[((occupied & mask) * factor) >> shift];
    }
};

struct MagicTables
{
    MagicTables();
    std::array<Magic, SQUARE_NB> bishop;
    std::array<Magic, SQUARE_NB> rook;
};

// Filled before main starts, so no other global may need slider attacks to initialise.
extern const MagicTables MAGICS;

inline Bitboard rook_attacks(Square square, Bitboard occupied)
{
    return MAGICS.rook[square].lookup(occupied);
}

inline Bitboard bishop_attacks(Square square, Bitboard occupied)
{
    return MAGICS.bishop[square].lookup(occupied);
}

inline Bitboard queen_attacks(Square square, Bitboard occupied)
{
    return rook_attacks(square, occupied) | bishop_attacks(square, occupied);
}

inline Bitboard pawn_attacks_bb(Color color, Bitboard pawns)
{
    return color == WHITE ? north_east(pawns) | north_west(pawns)
                          : south_east(pawns) | south_west(pawns);
}

// Attacks for any non-pawn piece type.
inline Bitboard attacks_of(PieceType type, Square square, Bitboard occupied)
{
    switch (type)
    {
        case KNIGHT: return TABLES.knight[square];
        case BISHOP: return bishop_attacks(square, occupied);
        case ROOK: return rook_attacks(square, occupied);
        case QUEEN: return queen_attacks(square, occupied);
        default: return TABLES.king[square];
    }
}

}  // namespace ce
