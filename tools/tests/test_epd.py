"""Tests for EPD parsing and the mate suite's data."""

from pathlib import Path

import chess
import pytest

from epd import load_epd, parse_epd

DATA = Path(__file__).resolve().parents[2] / "data"

# --- EPD parsing ----------------------------------------------------------


def test_parse_minimal_epd():
    record = parse_epd("4k3/8/8/8/8/8/8/4K2R w K - bm e1g1;")
    assert record is not None
    assert record.fen.startswith("4k3")
    assert record.best_moves == ["e1g1"]


def test_parse_full_fen_with_operations():
    record = parse_epd('6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1 bm a1a8; dm 1; id "back rank";')
    assert record is not None
    assert record.best_moves == ["a1a8"]
    assert record.mate_in == 1
    assert record.identifier == "back rank"
    assert chess.Board(record.fen).fen().startswith("6k1")


def test_parse_multiple_best_moves():
    record = parse_epd("6k1/5ppp/8/8/8/8/8/R3R1K1 w - - 0 1 bm a1a8 e1e8;")
    assert record is not None
    assert set(record.best_moves) == {"a1a8", "e1e8"}


def test_parse_avoid_moves():
    record = parse_epd("6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1 am a1a2;")
    assert record is not None
    assert record.avoid_moves == ["a1a2"]
    assert record.is_solved_by("a1a8")
    assert not record.is_solved_by("a1a2")


def test_comments_and_blanks_are_skipped():
    assert parse_epd("") is None
    assert parse_epd("   ") is None
    assert parse_epd("# a comment") is None


def test_malformed_epd_raises():
    with pytest.raises(ValueError, match="at least 4 board fields"):
        parse_epd("not a position")


def test_solved_by_requires_a_listed_move():
    record = parse_epd("6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1 bm a1a8;")
    assert record is not None
    assert record.is_solved_by("a1a8")
    assert not record.is_solved_by("a1a7")


# --- The mate suite -------------------------------------------------------


def test_mate_suite_loads():
    records = load_epd(DATA / "mates.epd")
    assert len(records) >= 20
    for record in records:
        assert record.best_moves
        assert record.mate_in in (1, 2)


def test_mate_suite_positions_are_legal_and_the_moves_too():
    """Independent check that the data itself is sound."""
    for record in load_epd(DATA / "mates.epd"):
        board = chess.Board(record.fen)
        legal = {move.uci() for move in board.legal_moves}
        for uci in record.best_moves:
            assert uci in legal, f"{uci} not legal in {record.fen}"


def test_mate_suite_moves_really_do_mate():
    """Mate-in-one entries must be verifiable in one move, with no search involved."""
    for record in load_epd(DATA / "mates.epd"):
        if record.mate_in != 1:
            continue
        board = chess.Board(record.fen)
        for uci in record.best_moves:
            board.push_uci(uci)
            assert board.is_checkmate(), f"{uci} does not mate in {record.fen}"
            board.pop()
