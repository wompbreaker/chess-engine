"""Build engine binaries from any commit, so releases can be played against each other.

Only the current engine lives on the main line. Older ones are rebuilt from git into
``engines/<name>/``, each next to a ``build.json`` that says which commit and compiler
made it. Tournaments copy that record into their results.

    python3 tools/engines.py cpp-v3.5-v8.1   # the seven historical engines, v3.5 to v8.1
    python3 tools/engines.py v9              # one release
    python3 tools/engines.py HEAD --name candidate

A tournament enters them by name. ``dev`` is the working tree's own release build, and
``stockfish-2400`` is the installed Stockfish, limited to 2400 Elo.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
ENGINES = ROOT / "engines"
DEV_BINARY = ROOT / "build" / "release" / "bin" / "chess-engine"
#: Every release, oldest first. Append each new one: charts and run names use this order.
RELEASES = ("v3.5", "v4", "v5", "v6", "v7", "v8", "v8.1", "v9")
_SUFFIX = ".exe" if sys.platform == "win32" else ""
_STOCKFISH = re.compile(r"stockfish-(\d+)")
#: What Stockfish 17 accepts as ``UCI_Elo``.
STOCKFISH_ELO = range(1320, 3191)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=ROOT, check=True, capture_output=True, text=True
    ).stdout.strip()


def stockfish_elo(name: str) -> int | None:
    """The limit in a name like ``stockfish-2400``; None for this project's engines."""
    match = _STOCKFISH.fullmatch(name)
    if match is None:
        return None
    elo = int(match.group(1))
    if elo not in STOCKFISH_ELO:
        raise SystemExit(f"{name}: Elo must be {STOCKFISH_ELO[0]} to {STOCKFISH_ELO[-1]}")
    return elo


def binary_path(name: str, engine_dir: Path = ENGINES) -> Path:
    """Where the engine called ``name`` lives, whether or not it has been built."""
    if stockfish_elo(name) is not None:
        # Debian and Ubuntu install it in /usr/games, which is not on every PATH.
        found = shutil.which("stockfish") or shutil.which("stockfish", path="/usr/games")
        return Path(found or "stockfish")
    if name == "dev":
        return DEV_BINARY.with_name(DEV_BINARY.name + _SUFFIX)
    return engine_dir / name / f"chess-engine{_SUFFIX}"


def describe(name: str, engine_dir: Path = ENGINES) -> dict[str, Any]:
    """What is known about a binary: its checksum and, if recorded, how it was built."""
    path = binary_path(name, engine_dir)
    info: dict[str, Any] = {"name": name, "sha256": sha256(path)}
    record = path.with_name("build.json")
    if stockfish_elo(name) is not None:
        banner = subprocess.run([path, "quit"], check=True, capture_output=True, text=True).stdout
        info["version"] = banner.splitlines()[0]
        info["elo_limit"] = stockfish_elo(name)
    elif name == "dev":
        # The build may be older than the working tree, so this commit is only a hint.
        info["working_tree"] = tree_state()
    elif record.exists():
        info["build"] = json.loads(record.read_text(encoding="utf-8"))
    return info


def tree_state() -> dict[str, Any]:
    """The checked-out commit, and whether tracked files differ from it."""
    return {
        "commit": git("rev-parse", "HEAD"),
        "modified": bool(git("status", "--porcelain", "--untracked-files=no")),
    }


def compiler(build_dir: Path) -> str:
    for path in build_dir.glob("CMakeFiles/*/CMakeCXXCompiler.cmake"):
        text = path.read_text(encoding="utf-8")
        found = [
            re.search(rf'set\(CMAKE_CXX_COMPILER_{key} "(.*?)"\)', text)
            for key in ("ID", "VERSION")
        ]
        return " ".join(match.group(1) for match in found if match)
    return "unknown"


def build(ref: str, name: str | None = None, engine_dir: Path = ENGINES) -> list[str]:
    """Build every engine in ``ref`` and install it; returns the engines' names."""
    commit = git("rev-parse", f"{ref}^{{commit}}")
    archive = subprocess.run(
        ["git", "archive", "--format=tar", commit], cwd=ROOT, check=True, capture_output=True
    ).stdout
    installed = []
    with tempfile.TemporaryDirectory(prefix="chess-engine-") as directory:
        tree = Path(directory) / "tree"
        out = Path(directory) / "build"
        with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
            tar.extractall(tree, filter="data")
        # The engine lived in cpp/ until the seven versions were retired to their tag.
        source = tree if (tree / "CMakeLists.txt").exists() else tree / "cpp"
        configure = ["cmake", "-S", str(source), "-B", str(out)]
        configure += ["-DCMAKE_BUILD_TYPE=Release", "-DCE_BUILD_TESTS=OFF"]
        subprocess.run(configure, check=True, stdout=subprocess.DEVNULL)
        jobs = str(os.cpu_count() or 1)
        subprocess.run(
            ["cmake", "--build", str(out), "--config", "Release", "--parallel", jobs],
            check=True,
            stdout=subprocess.DEVNULL,
        )
        for binary in sorted((out / "bin").glob(f"chess-engine*{_SUFFIX}")):
            version = binary.name.removesuffix(_SUFFIX).removeprefix("chess-engine").lstrip("-")
            target = binary_path(version or name or ref.replace("/", "-"), engine_dir)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(binary, target)
            record = {
                "ref": ref,
                "commit": commit,
                "compiler": compiler(out),
                "build_type": "Release",
                "sha256": sha256(target),
            }
            target.with_name("build.json").write_text(
                json.dumps(record, indent=2) + "\n", encoding="utf-8"
            )
            installed.append(target.parent.name)
    return installed


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("ref", help="a tag, branch or commit")
    parser.add_argument("--name", help="engine name, when the commit builds only one")
    args = parser.parse_args()
    if args.name == "dev":
        parser.error("'dev' is the working tree's own build")
    for name in build(args.ref, args.name):
        print(f"{name:<8} {binary_path(name).relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
