"""Result bookkeeping for tools/tournament.py (the cutechess run itself is not tested)."""

from __future__ import annotations

import hashlib
import json
import random
import sys
import time
from pathlib import Path

import chess
import pytest

import tournament
from engines import describe
from stats import MatchResult
from uci import UciProcess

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


ENDINGS_PGN = """[Event "?"]
[White "v5"]
[Black "v8.1"]
[Result "0-1"]

1. f3 {0.00/1 0s} e5 {0.00/1 0s} 2. g4 {0.00/1 0s} Qh4# {+M1/1 0s, Black mates}
0-1

[Event "?"]
[White "v8.1"]
[Black "v5"]
[Result "1-0"]

1. e4 {+9.00/1 0s} e5 {-9.00/1 0s, White wins by
adjudication} 1-0

[Event "?"]
[White "v5"]
[Black "v8.1"]
[Result "1/2-1/2"]

1. d4 {0.00/1 0s} d5 {0.00/1 0s, Draw by stalemate} 1/2-1/2

[Event "?"]
[White "v8.1"]
[Black "v5"]
[Result "1-0"]

{Black disconnects} 1-0

[Event "?"]
[White "v5"]
[Black "v8.1"]
[Result "*"]

1. c4 {0.00/1 0s} *
"""


def test_read_endings():
    assert [game[3] for game in tournament.read_endings(ENDINGS_PGN)] == [
        "checkmate",
        "adjudication",
        "rule",
        "forfeit",
    ]


def test_release_order():
    names = {"v8.1", "dev", "v3.5", "v5", "v8"}
    assert tournament.release_order(names) == ["v3.5", "v5", "v8", "v8.1", "dev"]


def test_draw_plots(tmp_path):
    pytest.importorskip("matplotlib")
    assert tournament.draw_plots(ENDINGS_PGN, tmp_path / "plots.png")
    assert (tmp_path / "plots.png").read_bytes().startswith(b"\x89PNG")
    assert not tournament.draw_plots("", tmp_path / "empty.png")
    assert not (tmp_path / "empty.png").exists()


@pytest.mark.parametrize(
    ("argv", "expected"),
    [
        ([], "roundrobin_v3.5-to-v8.1_tc10+0.1"),
        (["--versions", "v8.1", "v5", "v6"], "roundrobin_v5+v6+v8.1_tc10+0.1"),
        (["--gauntlet", "v8.1", "--depth", "5"], "gauntlet_v8.1-vs-v3.5-to-v8_depth5"),
        (["--versions", "v8.1", "v6", "--sprt", "0", "5"], "sprt_v8.1-vs-v6_tc10+0.1"),
        (["--versions", "dev", "v8.1"], "match_dev-vs-v8.1_tc10+0.1"),
        (["--versions", "dev", "v8", "v8.1"], "roundrobin_v8+v8.1+dev_tc10+0.1"),
        (["--versions", "v5", "v6", "--nodes", "5000"], "match_v5-vs-v6_nodes5000"),
        (["--versions", "v5", "v6", "--tc", "40/1:00"], "match_v5-vs-v6_tc40in1m00"),
    ],
)
def test_run_name(argv, expected):
    started = time.strptime("2026-12-14 15:30:00", "%Y-%m-%d %H:%M:%S")
    name = tournament.run_name(tournament.parse_args(argv), started)
    assert name == f"2026-12-14_153000_{expected}"


def test_run_record_names_the_builds(tmp_path):
    engine = tmp_path / "v8" / "chess-engine"
    engine.parent.mkdir()
    engine.write_bytes(b"binary")
    engine.with_name("build.json").write_text('{"commit": "abc"}', encoding="utf-8")
    argv = ["--engine-dir", str(tmp_path), "--cutechess", sys.executable]
    record = tournament.run_record(tournament.parse_args(argv), ["v8"], ["cutechess-cli"])
    assert record["engines"] == [
        {
            "name": "v8",
            "sha256": hashlib.sha256(b"binary").hexdigest(),
            "build": {"commit": "abc"},
        }
    ]
    assert len(record["tools"]["commit"]) == 40


def test_stockfish_plays_with_limited_strength(monkeypatch, tmp_path):
    program = tmp_path / "stockfish"
    program.write_text("#!/bin/sh\necho Stockfish 17.1\n", encoding="utf-8")
    monkeypatch.setattr("engines.shutil.which", lambda *_args, **_kwargs: str(program))
    program.chmod(0o755)
    [entrant] = tournament.engine_entrants(["stockfish-2400"], tmp_path)
    assert entrant.cutechess_args() == [
        "-engine",
        "name=stockfish-2400",
        f"cmd={program}",
        "proto=uci",
        "option.UCI_LimitStrength=true",
        "option.UCI_Elo=2400",
    ]
    record = describe("stockfish-2400")
    assert (record["version"], record["elo_limit"]) == ("Stockfish 17.1", 2400)


@pytest.mark.parametrize("elo", [1319, 3191])
def test_stockfish_limits_out_of_range_are_rejected(elo, tmp_path):
    with pytest.raises(SystemExit, match="1320 to 3190"):
        tournament.engine_entrants([f"stockfish-{elo}"], tmp_path)


# --- Progression --------------------------------------------------------------------------------


def _pair_pgn(older: str, newer: str, pairs: list[tuple[str, str]]) -> str:
    """Two games per round on the same FEN, colours reversed; results are from white's side."""
    games = []
    for round_number, (first, second) in enumerate(pairs, start=1):
        fen = f"8/8/8/8/8/8/8/K{round_number}k w - - 0 1"
        for white, black, result in ((older, newer, first), (newer, older, second)):
            games.append(
                f'[Event "?"]\n[Round "{round_number}"]\n[White "{white}"]\n'
                f'[Black "{black}"]\n[Result "{result}"]\n[FEN "{fen}"]\n\n{result}\n'
            )
    return "\n".join(games)


def _match(tmp_path: Path, older: str, newer: str, pairs: list[tuple[str, str]]) -> Path:
    directory = tmp_path / f"{older}-vs-{newer}"
    directory.mkdir()
    (directory / "games.pgn").write_text(_pair_pgn(older, newer, pairs), encoding="utf-8")
    return directory


def test_read_pairs_scores_each_opening_for_the_newer_engine():
    # Pair 1: newer wins as black and draws as white (1.5). Pair 2: newer loses both (0).
    pgn = _pair_pgn("v4", "v5", [("0-1", "1/2-1/2"), ("1-0", "0-1")])
    assert sorted(tournament.read_pairs(pgn, "v5")) == [0.0, 1.5]


def test_read_pairs_drops_games_without_a_partner():
    pgn = _pair_pgn("v4", "v5", [("0-1", "1-0")])
    pgn += '\n[Event "?"]\n[Round "9"]\n[White "v4"]\n[Black "v5"]\n[Result "0-1"]\n\n0-1\n'
    assert tournament.read_pairs(pgn, "v5") == [2.0]


def test_read_pairs_matches_an_opening_split_over_two_rounds():
    # Rounds 1 and 2 share a FEN across their boundary, as when the openings are shifted.
    games = [
        (1, "v4", "v5", "a", "0-1"),
        (1, "v5", "v4", "b", "1-0"),
        (2, "v4", "v5", "b", "1/2-1/2"),
        (2, "v5", "v4", "c", "0-1"),
    ]
    pgn = "\n".join(
        f'[Event "?"]\n[Round "{number}"]\n[White "{white}"]\n[Black "{black}"]\n'
        f'[Result "{result}"]\n[FEN "{fen}"]\n\n{result}\n'
        for number, white, black, fen, result in games
    )
    assert tournament.read_pairs(pgn, "v5") == [1.5]


@pytest.mark.parametrize(
    ("path", "count"), [(tournament.OPENINGS, 600), (tournament.SPRT_OPENINGS, 7500)]
)
def test_every_line_of_an_openings_file_is_a_position(path, count):
    # cutechess takes each line as an opening, so a comment would shift the colour pairs.
    lines = path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == count
    for line in lines:
        assert chess.Board(line).fen(en_passant="legal") == line


def test_openings_are_distinct_and_the_files_share_none():
    files = [tournament.OPENINGS, tournament.SPRT_OPENINGS]
    lines = [line for path in files for line in path.read_text(encoding="utf-8").splitlines()]
    assert len({chess.Board(line).epd() for line in lines}) == len(lines)


def test_an_sprt_uses_its_own_openings_and_never_repeats_one():
    match = tournament.parse_args(["--versions", "a", "b"])
    assert match.openings == tournament.OPENINGS
    sprt = tournament.parse_args(["--versions", "a", "b", "--sprt", "0", "10", "--games", "15000"])
    assert sprt.openings == tournament.SPRT_OPENINGS
    with pytest.raises(SystemExit):
        tournament.parse_args(["--versions", "a", "b", "--sprt", "0", "10", "--games", "15002"])


class FakeEngine(UciProcess):
    """Scores a position by its length, so some are accepted and some are not."""

    def __init__(self):  # starts no process
        self.fen = ""

    def send(self, line):
        if line.startswith("position fen "):
            self.fen = line.removeprefix("position fen ")

    def ask(self, command, done):
        return [f"info depth 1 score cp {len(self.fen) - 60} nodes 1", "bestmove a2a3"]


def test_openings_do_not_depend_on_the_number_of_engines():
    def openings(engines):
        candidates = tournament.distinct_openings(random.Random(3), 8, set())
        return tournament.make_openings(
            [FakeEngine() for _ in range(engines)], candidates, count=250, depth=1, margin=3
        )

    assert openings(1) == openings(3)
    assert all(abs(len(fen) - 60) <= 3 for fen in openings(3))


def test_excluded_openings_are_skipped():
    first = next(tournament.distinct_openings(random.Random(3), 8, set()))
    again = tournament.distinct_openings(random.Random(3), 8, {chess.Board(first).epd()})
    assert next(again) != first


def test_pair_interval_is_narrower_when_pairs_cancel_out():
    # Every opening is won by white: 50% and no noise between pairs, unlike game by game.
    pairs = [1.0] * 18 + [2.0, 0.0]
    step = tournament.Step("v5", "v4", MatchResult(20, 20, 0), pairs)
    paired = step.elo_interval
    unpaired = step.result.elo_interval()
    assert paired[1] - paired[0] < unpaired[1] - unpaired[0]


def test_progression_chains_the_matches_and_adds_up(tmp_path):
    first = _match(tmp_path, "v3.5", "v4", [("0-1", "1-0")] * 6 + [("1/2-1/2", "1/2-1/2")] * 4)
    second = _match(tmp_path, "v4", "v5", [("0-1", "1/2-1/2")] * 5 + [("1-0", "0-1")] * 5)
    # Given out of order: the chain is put back in release order.
    steps = tournament.chain_steps([tournament.read_step(second), tournament.read_step(first)])
    assert [(step.older, step.newer) for step in steps] == [("v3.5", "v4"), ("v4", "v5")]
    totals = tournament.cumulative(steps)
    assert [name for name, _, _ in totals] == ["v3.5", "v4", "v5"]
    assert totals[2][1] == pytest.approx(steps[0].elo + steps[1].elo)
    assert totals[2][2] == pytest.approx((steps[0].sigma ** 2 + steps[1].sigma ** 2) ** 0.5)
    table = tournament.format_progression(steps)
    assert "| v4 vs v3.5 | 20 | 12 / 8 / 0 |" in table
    assert "| v5 vs v4 | 20 |" in table


def test_progression_refuses_a_broken_chain(tmp_path):
    first = _match(tmp_path, "v3.5", "v4", [("0-1", "1-0")])
    second = _match(tmp_path, "v5", "v6", [("0-1", "1-0")])
    steps = [tournament.read_step(first), tournament.read_step(second)]
    with pytest.raises(SystemExit, match="do not form a chain"):
        tournament.chain_steps(steps)


def test_progression_chart_is_written(tmp_path):
    pytest.importorskip("matplotlib")
    first = _match(tmp_path, "v3.5", "v4", [("0-1", "1-0")] * 6 + [("1-0", "0-1")] * 2)
    second = _match(tmp_path, "v4", "v5", [("1-0", "0-1")] * 4 + [("0-1", "1-0")])
    out = tmp_path / "progression.png"
    assert tournament.progression_command([str(first), str(second), "--out", str(out)]) == 0
    assert out.stat().st_size > 0
    assert out.with_suffix(".md").read_text(encoding="utf-8").startswith("Elo of each release")


def write_part(directory: Path, results: list[str], sha: str = "a") -> Path:
    """A finished run in which "new" has White in every game."""
    directory.mkdir()
    engines = [{"name": "new", "sha256": sha}, {"name": "old", "sha256": "b"}]
    (directory / "run.json").write_text(json.dumps({"engines": engines}))
    games = [
        f'[Event "?"]\n[White "new"]\n[Black "old"]\n[Result "{result}"]\n\n1. e4 {result}\n'
        for result in results
    ]
    (directory / "games.pgn").write_text("\n".join(games))
    return directory


def test_combine_joins_the_parts_of_a_match(tmp_path, capsys):
    parts = [
        write_part(tmp_path / "0", ["1-0", "1-0", "1/2-1/2"]),
        write_part(tmp_path / "1", ["0-1", "1-0"]),
    ]
    out = tmp_path / "all"
    argv = [*map(str, parts), "--sprt", "0", "10", "--out", str(out)]
    assert tournament.combine_command([*argv, "--games", "5"]) == 0
    assert "new: 3W 1L 1D" in capsys.readouterr().out
    assert len(tournament.read_results((out / "games.pgn").read_text())) == 5
    assert len(json.loads((out / "run.json").read_text())["parts"]) == 2
    assert "SPRT [0, 10]: continue" in (out / "standings.txt").read_text()


def test_combine_reports_missing_games(tmp_path):
    part = write_part(tmp_path / "0", ["1-0"])
    argv = [str(part), "--sprt", "0", "10", "--out", str(tmp_path / "all"), "--games", "2"]
    assert tournament.combine_command(argv) == 1


def test_combine_refuses_different_builds(tmp_path):
    parts = [write_part(tmp_path / "0", ["1-0"]), write_part(tmp_path / "1", ["1-0"], sha="c")]
    with pytest.raises(SystemExit, match="same engines"):
        tournament.combine_runs(parts)
