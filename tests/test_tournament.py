"""Result bookkeeping for tools/tournament.py (the cutechess run itself is not tested)."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import tournament

PGN = """[Event "?"]
[White "v8.1"]
[Black "v5"]
[Result "1-0"]

1. e4 e5 1-0

[Event "?"]
[White "v5"]
[Black "v8.1"]
[Result "1/2-1/2"]

1. d4 d5 1/2-1/2

[Event "?"]
[White "v5"]
[Black "v3.5"]
[Result "0-1"]

1. c4 *

[Event "?"]
[White "v3.5"]
[Black "v8.1"]
[Result "*"]

1. f3 *
"""


def test_read_results_skips_unfinished_games():
    assert tournament.read_results(PGN) == [
        ("v8.1", "v5", "1-0"),
        ("v5", "v8.1", "1/2-1/2"),
        ("v5", "v3.5", "0-1"),
    ]


def test_standings_and_head_to_head():
    games = tournament.read_results(PGN)
    table = tournament.standings(games)
    assert (table["v8.1"].wins, table["v8.1"].losses, table["v8.1"].draws) == (1, 0, 1)
    assert (table["v5"].wins, table["v5"].losses, table["v5"].draws) == (0, 2, 1)
    points = tournament.head_to_head(games)
    assert points[("v8.1", "v5")] == 1.5
    assert points[("v5", "v8.1")] == 0.5
    report = tournament.format_report(games)
    assert report.splitlines()[0] == "3 games"
    ranking = [line.split()[1] for line in report.splitlines()[3:6]]
    assert ranking == ["v3.5", "v8.1", "v5"]  # by score: 1.0, 0.75, 0.167
