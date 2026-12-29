"""Tests for combining the parts of a training data run."""

import hashlib
import json

import pytest

from datagen import combine

A = "4k3/8/8/8/8/8/4P3/4K3 w - - 0 1"
A_LATER = "4k3/8/8/8/8/8/4P3/4K3 w - - 4 9"
A_BLACK = "4k3/8/8/8/8/8/4P3/4K3 b - - 0 1"
B = "4k3/8/8/8/8/8/3P4/4K3 w - - 0 1"


def write_part(directory, name, train, held_out, **changes):
    directory.mkdir(exist_ok=True)
    summary = {"seed": 1, "first_game": 0, "nodes": 5000, "games": 10, "draws": 4}
    summary |= {"threads": 4, "seconds": 90} | changes
    (directory / f"{name}.json").write_text(json.dumps(summary))
    for kind, fens in (("train", train), ("held-out", held_out)):
        text = "".join(f"{fen} | 12 | 0.5\n" for fen in fens)
        (directory / f"{name}.{kind}.txt").write_text(text)


def test_removes_duplicates_and_prefers_the_held_out_file(tmp_path):
    write_part(tmp_path / "one", "p", [A, A_LATER, A_BLACK, B], [])
    write_part(tmp_path / "two", "p", [A], [B], first_game=10)
    run = combine(tmp_path, tmp_path / "out", "abc")
    train = (tmp_path / "out" / "train.txt").read_text()
    assert train == f"{A} | 12 | 0.5\n{A_BLACK} | 12 | 0.5\n"
    assert (tmp_path / "out" / "held-out.txt").read_text() == f"{B} | 12 | 0.5\n"
    assert run["files"]["train.txt"]["duplicates"] == 3


def test_records_the_run(tmp_path):
    write_part(tmp_path, "one", [A], [])
    write_part(tmp_path, "two", [B], [], first_game=10, games=5)
    combine(tmp_path, tmp_path / "out", "abc")
    run = json.loads((tmp_path / "out" / "run.json").read_text())
    assert (run["commit"], run["seed"], run["nodes"]) == ("abc", 1, 5000)
    assert run["totals"] == {"games": 15, "draws": 8}
    assert len(run["parts"]) == 2
    data = (tmp_path / "out" / "train.txt").read_bytes()
    assert run["files"]["train.txt"]["sha256"] == hashlib.sha256(data).hexdigest()


@pytest.mark.parametrize(
    ("changes", "message"),
    [({"first_game": 9}, "two parts"), ({"first_game": 10, "nodes": 1}, "differ in nodes")],
)
def test_rejects_parts_that_do_not_belong_together(tmp_path, changes, message):
    write_part(tmp_path, "one", [A], [])
    write_part(tmp_path, "two", [B], [], **changes)
    with pytest.raises(ValueError, match=message):
        combine(tmp_path, tmp_path / "out", "abc")


def test_rejects_an_empty_folder(tmp_path):
    with pytest.raises(ValueError, match="no parts"):
        combine(tmp_path, tmp_path / "out", "abc")
