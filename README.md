# UCI Chess Engine With Computer Vision Support

[![CI](https://github.com/wompbreaker/chess-engine/actions/workflows/ci.yml/badge.svg)](https://github.com/wompbreaker/chess-engine/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![C++20](https://img.shields.io/badge/C%2B%2B-20-blue)

A UCI chess engine written from scratch in C++20, built as a learning project. It was
developed version by version in Python first, then ported to C++, where all further work
happens.

The goal is **not** to produce a top-tier engine in one go. It is to build each
component properly, understand why it works, and prove it correct before moving on. The
engine uses bitboards, a small neural network (NNUE) trained on its own games, and a minimax
search with alpha-beta pruning. The evaluation sits behind an interface, so the network
replaced the hand-written evaluation without touching the search.

**Current state (v9):** legal move generation verified by perft, a neural network evaluation,
and an alpha-beta search with a transposition table, enhanced move ordering, null-move,
futility and late move pruning, late move reductions and aspiration windows. The search runs on a worker thread behind a
complete UCI interface, so it loads in any chess GUI, responds to `stop` promptly and
supports pondering. The depth-4 benchmark uses 9,291 nodes.

---

## Table of Contents

- [Quick start](#quick-start)
- [What this project is building](#what-this-project-is-building)
- [Roadmap and progress](#roadmap-and-progress)
- [Project layout](#project-layout)
- [Prerequisites](#prerequisites)
- [Development commands](#development-commands)
- [Comparing versions](#comparing-versions)
- [The Python engine](#the-python-engine)
- [Testing strategy](#testing-strategy)
- [Design decisions](#design-decisions)
- [Glossary](#glossary)
- [Changelog](./CHANGELOG.md)
- [License](./LICENSE)

---

## Quick Start

Requires CMake 3.20+ and a C++20 compiler (GCC 13, Clang 16 and MSVC 2022 work).

```bash
git clone https://github.com/wompbreaker/chess-engine.git
cd chess-engine
cmake --preset release
cmake --build --preset release --parallel
build/release/bin/chess-engine          # speaks UCI on stdin
build/release/bin/chess-engine bench    # or: perft <depth>, d
```

On x86 the build targets `x86-64-v3`, which needs a CPU with AVX2 and BMI2: Intel since 2013
(Haswell), AMD since 2015 (Excavator). On an older one the engine stops with an illegal
instruction. Configure with `-DCE_ARCH=x86-64` to build for any 64-bit x86 CPU, about 9% slower,
or with `-DCE_ARCH=native` for exactly the CPU of this machine.

### Install cutechess-cli

You can install cutechess-cli on Ubuntu by building it from source with CMake and Qt6.

Install Dependencies

```bash
sudo apt update
sudo apt install git build-essential cmake qt6-base-dev qt6-svg-dev qt6-base-dev-tools qt6-5compat-dev
```

Clone the [official cutechess repo](https://github.com/cutechess/cutechess)

```bash
cd ~
git clone https://github.com/cutechess/cutechess.git
cd cutechess
cmake -S . -B build
cmake --build build -j$(nproc)
```

Add cutechess to PATH

```bash
sudo cp build/cutechess-cli /usr/local/bin/
```

### Playing against the engine

Run the engine interactively with cutechess GUI:

```bash
cutechess
```

Add the engine:
- Click Tools → Settings → Engines → Add
- Name: `chess-engine`
- Command: `/path/to/chess-engine/build/release/bin/chess-engine`
- Working Directory: `/path/to/chess-engine`
- Protocol: `UCI`

Then click "OK" and start a new game.

---

## What this project is building

A chess engine is four largely independent pieces:

1. **Board representation** — how a position is stored in memory, and how moves change
   it. Everything else is built on this, so it must be fast and exactly correct.
2. **Move generation** — producing the list of legal moves in a position. A single bug
   here silently corrupts everything above it, which is why it is verified exhaustively
   before anything else is written.
3. **Evaluation** — a function that looks at a position and returns a number saying who
   is better and by how much, without searching ahead.
4. **Search** — looking ahead through sequences of moves to find the one that leads to
   the best evaluation the opponent cannot prevent.

Plus a **UCI interface** so chess GUIs and tournament tools can talk to the engine.

The project order is deliberate: **correctness first, strength second, speed third.**
Move generation is proven with perft before evaluation is written, and evaluation exists
before search optimisations, because debugging a search bug on top of a move generation
bug is close to impossible.

---

## Roadmap and progress

Progress is tracked on the [project board](https://github.com/users/wompbreaker/projects/1/views/1).

| Phase | Description | Status |
|-------|-------------|--------|
| 0 | Project scaffolding, CI, linting, type checking | **Done** |
| 1 | Types, bitboards, Zobrist hashing, board + FEN | **Done** |
| 2 | Move encoding, attack tables, move generation, make/unmake | **Done** |
| 3 | Perft validation (correctness gate) | **Done** |
| 3.5 | UCI stub — playable in a GUI | **Done** |
| 4 | Static evaluation (material, PSTs, pawns, king safety) | **Done** |
| 5 | Core search (negamax, alpha-beta, quiescence, time management) | **Done** |
| 6 | Search enhancements (TT, move ordering, null move, LMR) | **Done** |
| 7 | Full UCI (threading, `stop`, pondering, options) | **Done** |
| 8 | Strength testing and tuning (SPRT, Texel tuning) | **Done** |
| 9 | NNUE: interface, training data, training and the first network | **Done** |
| 10 | C++ port, one binary per version | **Done** |

### Done so far

Phases 0 to 8 were built in Python, so they mention Python tools. That engine now lives in
[python/](python/README.md).

**Phase 0 — Scaffolding.** `pyproject.toml` with a src-layout package, dev dependencies,
GitHub Actions CI, a `Makefile`, `ruff` linting and `mypy --strict` type checking.

**Phase 1 — Board representation.** Square indexing, colour/piece/square types, bitboard
primitives with 64-bit masking, precomputed geometry tables (rays, between-squares,
passed-pawn masks, king zones), Zobrist hashing, and a `Position` class holding both
bitboards and a piece-on-square array with FEN parsing and serialisation.

**Phase 2 — Move generation.** A 16-bit move encoding, precomputed knight/king/pawn
attack tables, ray-scan slider attacks, pseudo-legal move generation with a legality
filter, and `make_move`/`unmake_move` on an undo stack including castling, en passant,
promotions, and null moves.

**Phase 3 — Perft.** The correctness gate. Node counts verified against published values
for the six standard test positions plus fourteen edge-case positions that each isolate
a rule engines commonly get wrong. A `perft_divide` tool compares against a reference
implementation and automatically narrows a mismatch down to the shallowest wrong
position.

**Phase 3.5 — UCI stub.** Enough of the protocol to load in a GUI, with debug commands
(`d`, `eval`, `perft`, `bench`).

**Phase 4 — Static evaluation.** The `Evaluator` protocol that the search depends on —
the seam NNUE will later plug into — and a classical tapered evaluation behind it:
material, generated piece-square tables, pawn structure (isolated, doubled, backward,
passed) cached by a pawn-only hash key, mobility, king safety, bishop pair, rook files,
and outposts. `go` now picks the best move by full evaluation after one ply.

**Phase 5 — Core search.** Fail-soft negamax with alpha-beta pruning, iterative
deepening, a triangular principal-variation table, and quiescence search with stand-pat
and delta pruning. Mate scores are adjusted by distance so faster mates are preferred,
and draws by repetition, the fifty-move rule and insufficient material are detected.
A time manager converts UCI clock information into soft and hard deadlines.

**Phase 6 — Search enhancements.** A transposition table with depth-preferred
replacement and node-relative mate scores, packed into fixed-size arrays so its memory
use matches the `Hash` setting; move ordering by table move, promotions,
winning captures, killers, history and losing captures, with static exchange evaluation;
null-move pruning with a zugzwang guard; and late move reductions with full-depth
re-searches when needed. The depth-4 benchmark uses 28,499 nodes, down from 225,394.

**Phase 7 — Full UCI.** The search runs on a worker thread, so the main thread stays in
its read loop and a command arriving mid-search is answered immediately. `stop` ends a
search in about a tenth of a second, `ponder` and `ponderhit` are implemented with the
clock switching over on the hit, `searchmoves` restricts the root, and the `Hash`,
`Threads`, `Move Overhead`, `Ponder` and `Clear Hash` options are wired up.

**Phase 8 — Strength testing and tuning.** Infrastructure for answering "did that change
actually help?". A self-play match runner plays paired games from randomised openings, an
SPRT decides accept/reject/keep-playing after every pair, a verified forced-mate suite
acts as a tactical regression gate, the benchmark has a recorded baseline that `make
check` enforces, and a Texel tuner fits evaluation weights to self-play results.

**Phase 9 — NNUE.** A [design](docs/nnue.md), a generator that makes training data from
self-play, a training program, and an evaluator that updates its accumulators from move to
move. The first network learned only from this engine's own games and is the default since v9.

**Phase 10 — C++ port.** Every version, v3.5 to v8.1, was ported to C++, so they could play
each other and show what each phase was worth ([results](#results)). Since then there is one
engine, and the aim is strength and speed. Each release gets a tag, so
[tools/engines.py](#comparing-versions) can rebuild it as an opponent for the next.

---

## Project layout

```
CMakeLists.txt, CMakePresets.json   Build; presets are release, clang, debug (ASan, UBSan) and tsan

src/
  main.cpp         Entry point
  types.hpp        Colours, piece types, squares, castling constants
  bitboard.hpp     64-bit set operations and precomputed geometry tables
  magic.cpp        Magic numbers and lookup tables for slider attacks
  zobrist.hpp      Fixed random keys for position hashing
  position.*       Bitboards + piece array, FEN, attacks, make/unmake
  move.*           16-bit move encoding and UCI move strings
  movegen.*        Pseudo-legal generation and legality filtering
  perft.*          Node counting and per-move divide
  text.*           String and number parsing helpers
  eval/
    evaluator.hpp  The interface the search depends on (the NNUE seam)
    weights.hpp    Every evaluation weight and piece-square table
    classical.*    Hand-written tapered evaluation
    nnue.*         Neural network evaluation with incremental updates
    nnue_network.* Network files and the output layer (plain C++ and AVX2)
  search/
    common.*       Shared search types, mate scores, repetition, stop events
    searcher.*     Negamax, alpha-beta, iterative deepening, quiescence
    tt.*           Transposition table
    huge_pages.hpp Allocator that gives it huge memory pages on Linux
    ordering.*     Static exchange evaluation, killers, history, move picker
    time_manager.* UCI limits and soft/hard time budgets
  uci/engine.*     Protocol loop, worker thread, debug commands
  datagen/         Self-play program that makes training data for the neural network

tests/             GoogleTest unit tests

docs/nnue.md       Design of the neural network evaluation

data/
  perft_*.epd      Perft positions with expected node counts
  mates.epd        Forced-mate positions with their solutions
  openings.epd     600 balanced openings for matches between releases
  openings_sprt.epd  7500 more, none in common, for SPRTs during development

tools/             Python tooling around the engine; drives it over UCI
  engines.py       Builds engines from any tag or commit into engines/
  tournament.py    Tournaments through cutechess-cli, standings, progression
  tournament_plot.py  Charts of a finished tournament
  stats.py         Elo estimates and SPRT
  datagen.py       Combines the parts of a training data run
  nnue.py          Turns the trainer's output into a network file for the engine
  epdsuite.py, epd.py  Runs an EPD suite and reports the solve rate
  perft_divide.py  Finds move generation bugs by bisecting against python-chess
  uci.py           Talks to a UCI engine over pipes
  tests/           Tests for the tooling

training/          Rust program that trains the network with bullet, and a Google Colab notebook
                   that runs it

networks/          Trained networks with the records of their training

results/           Tournament runs kept as evidence
python/            The original Python engine, frozen
```

---

## Prerequisites

| Tool | Needed for |
|------|-----|
| **CMake 3.20+ and a C++20 compiler** | The engine. GoogleTest is downloaded at configure time. |
| **Python 3.12+ and [uv](https://docs.astral.sh/uv/)** | The tooling in `tools/` and the commit hooks. Not needed to build or test the engine. |
| **clang-tidy** | The commit hooks. Run `cmake --preset release` first: it reads that build's compile commands. |
| **Rust and an NVIDIA GPU** | Only for training a network. The Colab notebook provides both. |
| **[cutechess](#install-cutechess-cli)** | Tournaments, and playing against the engine by hand. |

The engine itself has **no dependencies** beyond the standard library. This is deliberate:
the point is to understand the algorithms, not to call someone else's.

### Why `python-chess` is only a reference

Move generation bugs are the single most common reason hobby engines fail, and they are
very hard to find by inspection. Having a known-correct implementation to diff against
turns "my perft count is wrong somewhere in millions of nodes" into "this exact position
is missing this exact move". `tools/perft_divide.py --bisect` does exactly that with
python-chess, which the engine never uses.

---

## Development commands

```bash
make build         # release build
make test          # unit tests
make debug         # build and test under AddressSanitizer and UBSan
make tsan          # build and test under ThreadSanitizer
make perft-deep    # perft over billions of nodes; takes minutes
make bench         # fixed-depth node count and speed
make tactics       # solve rate on the forced-mate suite
make perft         # compare with python-chess and locate any bug
make tournament    # the working tree against v9
make check         # tests, and lint and tests for the Python tooling
make hooks         # install the commit hooks
```

CI builds and tests the engine on Ubuntu (GCC and Clang) and Windows, runs both sanitizer
builds and checks formatting. A separate workflow runs `make perft-deep` every night, and on
demand from the Actions tab. The Python tooling is only checked locally, by `make check` and
the hooks.

Commits follow [Conventional Commits](https://www.conventionalcommits.org/) (`feat:`, `fix:`, `test:`, ...).

### Measuring a change

The order matters. Cheap checks first, games last.

```bash
make test           # seconds: is it correct, and did search behaviour change at all?
make tactics        # seconds: are tactics still solved?
make tournament     # minutes: is it actually stronger?
```

A change that is only meant to be faster must leave the pinned node counts alone
(`tests/test_search.cpp` and the bench total in `tests/test_uci.cpp`). A change to the
search or evaluation will move them; update them in the same commit.

Only games can say whether a change made the engine stronger or weaker:

```bash
uv run python tools/tournament.py --versions dev v9 --sprt 0 5 --games 4000 --tc 5+0.05
```

An SPRT plays the openings in `data/openings_sprt.epd`, so that a release is measured on
openings that did not influence its development. Each opening is played once per colour, which
allows 15,000 games. The file was made with:

```bash
uv run python tools/tournament.py make-openings --count 7500 --depth 8 --seed 20261226 \
  --concurrency 4 --exclude data/openings.epd --out data/openings_sprt.epd
```

The `SPRT` workflow on GitHub plays the same test without using your own computer. It builds
both engines from their commits and splits the openings over ten runners:

```bash
gh workflow run sprt.yml -f candidate=<commit> -f base=<commit>
```

It always plays all games and applies the SPRT formula once at the end, so it does not stop
early. The `result` artifact has the games, the standings and the run record of every part.

### Training data

`datagen` plays the engine against itself and writes quiet positions with their score and the
result of the game, as described in [docs/nnue.md](docs/nnue.md):

```bash
build/release/bin/datagen --out positions --games 1000 --threads 4
```

The `Training data` workflow does this on ten runners and combines their output. The
`training-data` artifact has both files and a record of the run:

```bash
gh workflow run datagen.yml -f games=<total> -f seed=<new number>
```

### Neural network

The engine evaluates with the network from [networks/](networks/), which is compiled in. The UCI
option `EvalFile` loads another one. Its value `classical` selects the hand-written evaluation, and
`built-in` goes back. `tools/nnue.py` makes a network file from the
`quantised.bin` that the trainer writes:

```bash
uv run python tools/nnue.py quantised.bin first.nnue --scale 240
```

```
setoption name EvalFile value first.nnue
```

[training/train.ipynb](training/train.ipynb) trains a network from the `training-data` artifact on
a GPU in Google Colab and also makes the network file.
[docs/nnue.md](docs/nnue.md#training) explains the settings.

---


## Comparing versions

Only the current engine is on the main line. Older ones are rebuilt from git when they are
needed, into `engines/<name>/`, with a record of the commit and compiler:

```bash
uv run python tools/engines.py cpp-v3.5-v8.1            # v3.5, v4, v5, v6, v7, v8 and v8.1
uv run python tools/engines.py v9                       # a later release
uv run python tools/engines.py HEAD --name candidate    # any other commit
uv run python tools/tournament.py --versions v5 v6 v8.1 --games 40 --tc 5+0.05
uv run python tools/tournament.py --gauntlet dev --depth 5    # dev is build/release
```

The tag `cpp-v3.5-v8.1` holds the C++ ports of every Python version:

| Version | Plays by | bench (default depth) |
|---------|----------|-----------------------|
| v3.5 | best material after one ply, random among ties | perft 3: 199,466 |
| v4 | best classical evaluation after one ply, random among ties | perft 3: 199,466 |
| v5 | alpha-beta, quiescence, iterative deepening, time management | 225,394 |
| v6 | + transposition table, SEE/killer/history ordering, null move, LMR | 28,499 |
| v7 | v6 search plus a persistent root move list; worker thread, `ponder`, `searchmoves` | 28,499 |
| v8 | same engine as v7 (v8 added the Python tuning tools) | 28,499 |
| v8.1 | v7 plus the pre-port fixes and a 16-byte TT entry | 28,499 |

Each port gives the same perft counts, evaluations, and fixed-depth nodes and moves as its
Python tag. Two things differ on purpose: every port has v8.1's protocol handling, so none
can hang a tournament, and from v5 on a clock-limited search stops after depth 1 when only
one move is legal, which the Python tags do not do.

Matches between versions do not say how strong the engine is in general. For that, it can play
Stockfish with limited strength (`sudo apt install stockfish`), from 1320 to 3190 Elo:

```bash
uv run python tools/tournament.py --versions dev stockfish-2400 --games 100 --tc 10+0.1
```

The `Stockfish` workflow on GitHub plays several limits at once, on four runners each:

```bash
gh workflow run stockfish.yml -f engine=<commit> -f elos="2400 2600 2800 3000" -f games=200
```

The result is an estimate. The limits are approximate CCRL Blitz ratings, and a limited Stockfish
picks its move at a fixed depth, so it gains nothing from more time while this engine does. The
workflow therefore uses the time control of that list, 2 minutes and 1 second a move, by default.

Tournaments write PGN, the cutechess log and standings to `tournaments/<run>/`, where
`<run>` is `<date>_<time>_<format>_<engines>_<limit>`, so a listing sorts by date and says
what was played:

```
2026-12-14_153000_roundrobin_v3.5-to-v8.1_tc10+0.1
2026-12-14_160500_gauntlet_v8.1-vs-v3.5-to-v8_depth5
2026-12-14_171200_sprt_v6-vs-v8.1_tc10+0.1
```

`run.json` records each engine's commit and checksum, the compiler, the cutechess version, the
machine and the exact command.

When the games are over they also draw `plots.png` there: Elo against the field, wins,
draws and losses, head-to-head scores, and how the games ended (mate, adjudication, draw
by rule, or a time, crash or illegal-move forfeit). Pass `--no-plot` to skip it, or redraw
an earlier run:

```bash
uv run python tools/tournament.py plot tournaments/<run>
```

### Measuring progress between releases

To show what each release gained, play every version against the one before it. Pairs
that are far apart score close to 100%, and the Elo from that score is almost meaningless.
At 1000 games a match measures a step to about ±20 Elo (95%):

```bash
for pair in "v3.5 v4" "v4 v5" "v5 v6" "v6 v7" "v7 v8" "v8 v8.1" "v8.1 v9"; do
  uv run python tools/tournament.py --versions $pair --games 1000 --tc 5+0.05 --concurrency 3
done
uv run python tools/tournament.py progression tournaments/*_match_*
```

`progression` puts the matches in release order and refuses a chain with a gap. It writes
`tournaments/progression.png`, with the gain of each release and the running total above
the oldest, plus the same numbers as a Markdown table in `progression.md`. Intervals are
scored by colour-reversed pairs (pentanomial), because the two games played from one
opening are not independent. The total's interval widens along the chain, since the
uncertainty of every step adds up.

`tournaments/` is scratch space and not tracked. Copy a run worth keeping to `results/`.

### Results

Each release against the one before it, 1000 games at 5+0.05:

| Step | Games | W / D / L | Draws | Elo | 95% interval | Total Elo |
|---|---:|---:|---:|---:|---:|---:|
| v4 vs v3.5 | 1000 | 349 / 298 / 353 | 30% | -1 | [-19, +16] | -1 ± 18 |
| v5 vs v4 | 1000 | 1000 / 0 / 0 | 0% | +800 | [+800, +800] | +799 ± 18 |
| v6 vs v5 | 1000 | 905 / 71 / 24 | 7% | +480 | [+446, +521] | +1278 ± 42 |
| v7 vs v6 | 1000 | 357 / 307 / 336 | 31% | +7 | [-8, +22] | +1285 ± 44 |
| v8 vs v7 | 1000 | 319 / 330 / 351 | 33% | -11 | [-26, +4] | +1274 ± 47 |
| v8.1 vs v8 | 1000 | 350 / 283 / 367 | 28% | -6 | [-23, +12] | +1268 ± 50 |
| v9 vs v8.1 | 1000 | 942 / 43 / 15 | 4% | +569 | [+526, +623] | +1837 ± 70 |

v5 won all 1000 games against v4, so +800 is the tools' cap rather than a measurement, and
every later total includes it. The steps from v7 to v8.1 are too small for 1000 games to resolve.
v9 brought the C++-only search and the neural network.

Against Stockfish 17.1 with limited strength, at 120+1, v9 rates **about 3010 Elo**, 95% interval
[2990, 3030]:

| Stockfish limit | Games | W / D / L | Score | Elo difference | 95% interval |
|---|---:|---:|---:|---:|---:|
| 2900 | 200 | 115 / 40 / 45 | 67.5% | +127 | [+84, +175] |
| 3000 | 200 | 83 / 48 / 69 | 53.5% | +24 | [-18, +67] |
| 3100 | 200 | 47 / 50 / 103 | 36.0% | -100 | [-145, -58] |
| 3190 | 200 | 18 / 57 / 125 | 23.3% | -208 | [-255, -166] |

This is one rating fitted to all four matches. The interval covers only the luck of the games, not
how accurate Stockfish's limits are.

[results/](results/README.md) has the games, logs and charts, and says which build played
each match.

---

## The Python engine

[python/](python/README.md) holds the original implementation, frozen at v8.1. It is kept
for reference and is not needed for anything else in the repository.

---

## Testing strategy

Four kinds of test carry most of the weight:

**Perft.** Counting leaf nodes in the move tree and comparing against published values.
A single wrong, missing or extra move anywhere in the tree changes the count.

**Pinned node counts.** The search is deterministic at a fixed depth, so its node counts
are recorded. Any unintended change to move ordering, pruning or evaluation shows up.

**Invariant testing.** Incremental Zobrist keys must match a full recomputation;
`make_move` followed by `unmake_move` must restore the position; bitboards and the
piece array must agree; evaluation must be symmetric under colour reversal.

**Edge-case positions.** Dedicated positions isolate rules engines commonly break,
including en passant, castling through attacked squares, underpromotion and stalemate.

---

## Design decisions

**Hybrid board representation.** Bitboards support set-wise operations while the
piece-on-square array provides fast lookups.

**Plain `int` types, not enums.** Colours, piece types and squares are integer aliases.
They index tables directly.

**Pseudo-legal generation plus filtering.** Generate moves by piece movement rules,
then make each move and reject it if it leaves the king in check. This is slower than
pin-aware generation but simpler to verify.

**Make/unmake rather than copy-make.** Moves mutate the position and an undo stack
restores it. This supports incremental evaluation updates.

**Magic bitboards checked by a ray scan.** Sliding attacks are table lookups. The simple ray
scan they replaced still fills the tables, and the tests compare the two on every square. The
magic numbers are constants, so starting the engine does not have to search for them.

**Legal en passant state.** An en passant square is recorded only when the capture is
legal, preventing equivalent positions from receiving different transposition keys.

---

## Glossary

### Board representation

**Bitboard** — A 64-bit integer used as a set of squares, one bit per square.

**LERF (Little-Endian Rank-File)** — The square numbering convention used here: A1 = 0
and H8 = 63.

**Occupancy** — A bitboard of occupied squares, used to calculate sliding attacks.

**Mailbox / piece-square array** — A 64-entry array storing the piece on each square,
redundant with the bitboards but useful for direct lookups.

**FEN (Forsyth-Edwards Notation)** — A text description of piece placement, side to move,
castling rights, en passant square and move clocks.

**EPD (Extended Position Description)** — FEN plus named fields; used for perft test
positions and expected node counts.

**Zobrist hashing** — A position hash updated incrementally by XORing keys for pieces,
side to move, castling rights and en passant state.

### Pieces and moves

**Leaper** — A piece whose attacks do not depend on intervening pieces: knights, kings
and pawn captures.

**Slider** — A bishop, rook or queen whose attacks are blocked by other pieces.

**Ray attack** — The squares extending from a slider in one direction, up to and
including the first blocker.

**Magic bitboards** — A technique that finds a slider's attacks with one multiplication and
one table lookup, instead of scanning along each ray.

**Pseudo-legal move** — A move that follows piece movement rules but may leave its own
king in check.

**Legal move** — A pseudo-legal move that does not leave its own king in check.

**Pin** — A piece constrained from moving because that would expose its king to attack.

**Discovered check** — Check delivered by a piece whose line of attack was uncovered by
another piece moving.

**En passant** — A pawn capture of an enemy pawn that has just advanced two squares.

**Promotion / underpromotion** — A pawn reaching the last rank becomes another piece;
choosing a piece other than a queen is an underpromotion.

**Castling rights** — The remaining ability to castle, permanently lost when the king or
relevant rook moves or that rook is captured.

**Make / unmake** — Applying a move to a position and restoring the previous position
from the undo stack.

**Null move** — A search-only pass that gives the opponent a move without changing the
board; it is not legal chess.

**UCI (Universal Chess Interface)** — The text protocol used by chess GUIs to communicate
with engines.

### Testing

**Perft** — Counting leaf nodes in a move tree to validate move generation.

**Perft divide** — Perft counts broken down by root move to help localise a discrepancy.

**Differential testing** — Running two implementations on the same inputs and checking
that their results agree.

### Evaluation

**Centipawn (cp)** — One hundredth of a pawn's value, used as an evaluation unit.

**Static evaluation** — Scoring a position without searching ahead.

**Piece-square table (PST)** — Positional bonuses indexed by piece and square.

**Game phase** — A measure of how much material remains, used to blend middlegame and
endgame evaluations.

**Tapered evaluation** — Interpolating between separate middlegame and endgame scores.

**Mobility** — The number of useful squares available to a piece.

**Passed pawn** — A pawn with no enemy pawns ahead of it on its file or adjacent files.

**Isolated / doubled / backward pawn** — Common pawn-structure weaknesses: no friendly
pawn on an adjacent file; multiple friendly pawns on one file; or a pawn that cannot
advance safely or be supported by another pawn.

**NNUE (Efficiently Updatable Neural Network)** — A neural-network evaluation design
whose first layer can be updated incrementally as pieces move.

**Accumulator** — The incrementally maintained first layer of an NNUE network.

### Search

**Minimax** — Choosing moves under the assumption that both players play optimally.

**Negamax** — A minimax formulation using the fact that one side's score is the
negative of the opponent's score.

**Alpha-beta pruning** — Skipping branches that cannot change the result because a
better alternative is already known.

**Ply** — One move by one side; six plies are three moves per player.

**Node** — A position examined during search; nps means nodes per second.

**Principal variation (PV)** — The sequence of moves the search currently considers best.

**Iterative deepening** — Searching depth 1, then 2, then 3, using earlier results to
improve later searches and allowing the search to stop at any point.

**Quiescence search** — Extending search through captures until the position is quiet.

**Horizon effect** — Misjudging a position because a consequence lies just beyond the
search depth.

**Stand-pat** — In quiescence search, accepting the static evaluation without making a
capture.

**Transposition table (TT)** — A cache of previously searched positions keyed by their
Zobrist hashes.

**Bound (exact / lower / upper)** — Whether a stored search score is exact or only a
bound established by alpha-beta.

**Move ordering** — Trying promising moves first to make alpha-beta prune more.

**MVV-LVA** — “Most Valuable Victim, Least Valuable Attacker,” a heuristic for ordering
captures.

**SEE (Static Exchange Evaluation)** — Estimating the material result of a sequence of
captures on one square.

**Killer move** — A quiet move that caused a cutoff at the same search ply.

**History heuristic** — A score based on how often a move has caused a search cutoff.

**Null-move pruning** — Using a speculative pass to prove a position is sufficiently
good to prune; it must be guarded against zugzwang.

**Zugzwang** — A position where having to move is a disadvantage.

**Late move reductions (LMR)** — Searching later-ordered moves to reduced depth, then
re-searching at full depth if a move appears better than expected.

**Aspiration window** — Searching within a narrow score range around a previous result,
then widening it if necessary.

**Mate score** — A search score for forced mate, adjusted by distance to prefer faster
mates.

### Strength measurement

**Elo** — A rating scale where a 100-point difference corresponds to roughly a 64% score
for the stronger player.

**SPRT (Sequential Probability Ratio Test)** — A statistical method for deciding whether
a change improves playing strength.

**Texel tuning** — Fitting evaluation weights to game results using logistic regression.

**Bench** — Searching a fixed set of positions to a fixed depth and comparing the
resulting node count.

---

## License

[MIT](LICENSE)
