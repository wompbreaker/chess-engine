from engine.bitboard import (
    ADJACENT_FILES_BB,
    BETWEEN_BB,
    FILE_BB,
    LINE_BB,
    PASSED_PAWN_MASK,
    RANK_BB,
    SQUARE_BB,
    U64_MASK,
    aligned,
    east,
    lsb,
    more_than_one,
    msb,
    north,
    north_east,
    pop_lsb,
    popcount,
    scan_bits,
    shl,
    south,
    west,
)
from engine.types import A1, B1, C1, E1, E8, H1, H8, SQUARE_NB, square_from_name


def test_shl_truncates_to_64_bits():
    assert shl(1 << 63, 1) == 0
    assert shl(U64_MASK, 8) == 0xFFFF_FFFF_FFFF_FF00


def test_all_tables_fit_in_64_bits():
    tables = [SQUARE_BB, FILE_BB, RANK_BB, ADJACENT_FILES_BB]
    for table in tables:
        for bb in table:
            assert 0 <= bb <= U64_MASK


def test_bit_scanning_round_trips():
    bb = SQUARE_BB[A1] | SQUARE_BB[E1] | SQUARE_BB[H8]
    assert popcount(bb) == 3
    assert lsb(bb) == A1
    assert msb(bb) == H8
    assert scan_bits(bb) == [A1, E1, H8]
    square, rest = pop_lsb(bb)
    assert square == A1
    assert scan_bits(rest) == [E1, H8]


def test_more_than_one():
    assert not more_than_one(0)
    assert not more_than_one(SQUARE_BB[E1])
    assert more_than_one(SQUARE_BB[E1] | SQUARE_BB[E8])


def test_shifts_do_not_wrap_around_files():
    assert east(SQUARE_BB[H1]) == 0
    assert west(SQUARE_BB[A1]) == 0
    assert north_east(SQUARE_BB[H1]) == 0
    assert north(SQUARE_BB[H8]) == 0
    assert south(SQUARE_BB[A1]) == 0
    assert east(SQUARE_BB[A1]) == SQUARE_BB[B1]


def test_files_and_ranks_partition_the_board():
    assert sum(FILE_BB) == U64_MASK
    assert sum(RANK_BB) == U64_MASK


def test_between_is_exclusive_and_symmetric():
    assert BETWEEN_BB[A1][H1] == SQUARE_BB[B1] | SQUARE_BB[C1] | sum(
        SQUARE_BB[sq] for sq in range(3, 7)
    )
    for a in range(SQUARE_NB):
        for b in range(SQUARE_NB):
            assert BETWEEN_BB[a][b] == BETWEEN_BB[b][a]
            assert BETWEEN_BB[a][b] & (SQUARE_BB[a] | SQUARE_BB[b]) == 0


def test_between_is_empty_for_unaligned_squares():
    assert BETWEEN_BB[A1][square_from_name("b3")] == 0
    assert BETWEEN_BB[A1][B1] == 0


def test_line_includes_both_endpoints():
    for a in range(SQUARE_NB):
        for b in range(SQUARE_NB):
            if LINE_BB[a][b]:
                assert LINE_BB[a][b] & SQUARE_BB[a]
                assert LINE_BB[a][b] & SQUARE_BB[b]
                assert LINE_BB[a][b] == LINE_BB[b][a]


def test_aligned():
    assert aligned(A1, square_from_name("d1"), H1)
    assert aligned(A1, square_from_name("d4"), H8)
    assert not aligned(A1, square_from_name("d4"), H1)


def test_passed_pawn_mask_covers_three_files_ahead():
    mask = PASSED_PAWN_MASK[0][square_from_name("d4")]
    for name in ("c5", "d5", "e5", "c8", "d8", "e8"):
        assert mask & SQUARE_BB[square_from_name(name)]
    for name in ("b5", "f5", "d4", "d3", "c4"):
        assert not mask & SQUARE_BB[square_from_name(name)]
