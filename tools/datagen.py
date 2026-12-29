"""Combine the parts of a self-play data run into one training and one held-out file.

Every part comes from the `datagen` program: <name>.train.txt, <name>.held-out.txt and its
summary as <name>.json. Positions that occur more than once are kept once. The held-out
positions go first, so that no position is in both files.

    python3 tools/datagen.py parts/ --out combined --commit "$(git rev-parse HEAD)"

`run.json` records the commit, the settings, the totals and the checksums.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import Any

SETTINGS = ("seed", "nodes")
PER_PART = (*SETTINGS, "first_game", "threads", "seconds")


def position_of(line: bytes) -> bytes:
    """The part of a line that identifies the position: its FEN without the move counters."""
    return b" ".join(line.split(b" ", 4)[:4])


def check_parts(parts: list[dict[str, Any]]) -> None:
    """Raise ValueError unless the parts belong together and share no games."""
    for key in SETTINGS:
        if len({part[key] for part in parts}) != 1:
            raise ValueError(f"the parts differ in {key}")
    end = 0
    for part in sorted(parts, key=lambda part: int(part["first_game"])):
        if part["first_game"] < end:
            raise ValueError(f"game {part['first_game']} is in two parts")
        end = part["first_game"] + part["games"]


def merge(sources: Iterable[Path], target: Path, seen: set[int]) -> dict[str, Any]:
    """Write the lines whose position is not in `seen` yet, and add them to it."""
    digest = hashlib.sha256()
    positions = duplicates = 0
    with target.open("wb") as out:
        for source in sources:
            with source.open("rb") as lines:
                for line in lines:
                    # 64-bit hashes: 30 million positions would not fit in memory as text.
                    key = hash(position_of(line))
                    if key in seen:
                        duplicates += 1
                        continue
                    seen.add(key)
                    out.write(line)
                    digest.update(line)
                    positions += 1
    return {"positions": positions, "duplicates": duplicates, "sha256": digest.hexdigest()}


def combine(directory: Path, out: Path, commit: str) -> dict[str, Any]:
    summaries = sorted(directory.rglob("*.json"))
    if not summaries:
        raise ValueError(f"no parts in {directory}")
    parts = [json.loads(path.read_text(encoding="utf-8")) for path in summaries]
    check_parts(parts)
    out.mkdir(parents=True, exist_ok=True)

    seen: set[int] = set()
    files = {}
    for kind in ("held-out", "train"):
        sources = [path.with_suffix(f".{kind}.txt") for path in summaries]
        files[f"{kind}.txt"] = merge(sources, out / f"{kind}.txt", seen)

    totals = {key: sum(part[key] for part in parts) for key in parts[0] if key not in PER_PART}
    run = {
        "commit": commit,
        **{key: parts[0][key] for key in SETTINGS},
        "totals": totals,
        "files": files,
        "parts": parts,
    }
    (out / "run.json").write_text(json.dumps(run, indent=2) + "\n", encoding="utf-8")
    return run


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("parts", type=Path, help="folder with the parts, searched recursively")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--commit", required=True, help="commit that datagen was built from")
    args = parser.parse_args()
    try:
        run = combine(args.parts, args.out, args.commit)
    except (OSError, ValueError) as error:
        print(error, file=sys.stderr)
        return 1
    totals = run["totals"]
    print(
        f"{totals['games']} games: {totals['white_wins']} white wins, {totals['draws']} draws, "
        f"{totals['black_wins']} black wins"
    )
    for name, file in run["files"].items():
        print(f"{name}: {file['positions']} positions, {file['duplicates']} duplicates removed")
    hours = max(part["seconds"] for part in run["parts"]) / 3600
    print(f"longest part: {hours:.2f} hours")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
