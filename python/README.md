# The original Python engine

The engine was first written in Python, version by version, and then ported to C++. This
is that implementation, frozen at v8.1 plus one later fix (a clock-limited search stops
early when only one move is legal). It gets no new features; development continues in C++
at the top of the repository.

Every command runs from this directory:

```bash
uv sync
uv run python -m engine                 # UCI
uv run pytest                           # fast tests; add `-m slow` for deep perft
uv run python tools/bench.py --check    # node counts against data/bench.json
uv run python tools/epdsuite.py ../data/mates.epd --depth 4
uv run python tools/selfplay.py --pairs 20 --depth 3 --sprt
uv run python tools/tune.py data/positions.txt --out data/tuned.json
```

The tests read their positions from the top-level `data/`. They do not run in CI.

The tag `cpp-v3.5-v8.1` holds the last commit with all seven C++ ports and the checks that
compared each of them with its Python tag (`tools/version_parity.py`).
