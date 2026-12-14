# UCI Chess Engine With Computer Vision Support

[![CI](https://github.com/wompbreaker/chess-engine/actions/workflows/ci.yml/badge.svg)](https://github.com/wompbreaker/chess-engine/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python](https://img.shields.io/badge/python-3.12%2B-blue)

A UCI chess engine written from scratch in Python, built as a learning project,
with a planned port to C++ once the design is proven correct.

The goal is **not** to produce a top-tier engine in one go. It is to build each
component properly, understand why it works, and prove it correct before moving on. The
engine uses bitboards, a classical hand-written evaluation, and a minimax search with
alpha-beta pruning. The evaluation sits behind an interface so that a neural network
(NNUE) can replace it later without touching the search.

**Current state:** legal move generation is complete and verified by perft, a classical
tapered evaluation is in place, and an alpha-beta search with a transposition table,
enhanced move ordering, null-move pruning and late move reductions runs on a worker
thread behind a complete UCI interface. It loads in any chess GUI, responds to `stop`
promptly and supports pondering. It finds mates, wins hanging material and no longer
hangs pieces in exchanges. The depth-4 benchmark uses 28,499 nodes, down from 225,394,
about eight times fewer nodes. Self-play with SPRT, a forced-mate suite, a benchmark
baseline and a Texel tuner measure whether a change actually helps.

**C++ port:** every playable version, from the v3.5 stub to v8.1, now also exists as a
C++ binary that reproduces its Python tag exactly: the same perft counts, evaluations,
benchmark nodes and best moves. The C++ search is 50 to 100 times faster, and the
versions can play each other in a tournament to show what each phase added. See
[The C++ engines](#the-c-engines).

---

## Table of Contents

- [Quick start](#quick-start)
- [What this project is building](#what-this-project-is-building)
- [Roadmap and progress](#roadmap-and-progress)
- [Project layout](#project-layout)
- [Prerequisites](#prerequisites)
- [Development commands](#development-commands)
- [The C++ engines](#the-c-engines)
- [Testing strategy](#testing-strategy)
- [Design decisions](#design-decisions)
- [Glossary](#glossary)
- [Changelog](./CHANGELOG.md)
- [License](./LICENSE)

---

## Quick Start

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/wompbreaker/chess-engine.git
cd chess-engine
uv sync
```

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
- Name: `chess-engine-v4`
- Command: `/path/to/chess-engine/tools/run_stub.sh`
- Working Directory: `/path/to/chess-engine`
- Protocol: `UCI`

Then click "OK" and start a new game.

### Selfplay

To run the built-in selfplay match:

```bash
./tools/run_stub.sh selfplay
```

The match runs the two configured engines for one game. Override either engine's name,
command, or protocol with `ENGINE1_NAME`, `ENGINE1_CMD`, `ENGINE1_PROTO` and the
corresponding `ENGINE2_*` variables. For example:

```bash
ENGINE2_CMD=/path/to/other-engine ./tools/run_stub.sh selfplay
```

Both engines default to this project's `run_stub.sh` and use the UCI protocol. The PGN
is saved to a timestamped `selfplay-YYYYMMDD-HHMMSS.pgn` file.

To measure whether a change made the engine stronger, use the built-in match runner
described under [Measuring a change](#measuring-a-change) instead.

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

Progress is tracked on the [project board]("https://github.com/users/wompbreaker/projects/1/views/1").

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
| 9 | NNUE seams (interface only, no neural network) | Not started |
| 10 | C++ port, one binary per version | **Done** (optimisation ongoing) |

### Done so far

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

### What comes next

**Phase 9** defines the NNUE interface: incremental update hooks and a documented feature
set, with no neural network behind it yet.

**Phase 10** has its first milestone: each version is ported to C++ with exact
parity, and the Python engine is the behavioural specification. Next comes speed work
that does not change behaviour (magic bitboards, allocation-free move lists, profile-guided
builds), gated on every version's parity. Behaviour changes become new versions
rather than edits to old ones.

---

## Project layout

```
src/engine/
  types.py       Colours, piece types, squares, castling constants, FEN characters
  bitboard.py    64-bit set operations and precomputed geometry tables
  zobrist.py     Fixed-seed random keys for position hashing
  board.py       Position: bitboards + piece array, FEN, attacks, make/unmake
  move.py        16-bit move encoding and UCI move strings
  attacks.py     Precomputed leaper attacks, ray-scan slider attacks
  movegen.py     Pseudo-legal generation, legality filtering, mate/stalemate
  perft.py       Node counting and per-move divide
  eval/
    __init__.py  Evaluator protocol (the NNUE seam)
    terms.py     Every tunable weight, plus the Weights set a tuner fits
    psqt.py      Piece-square tables, generated from chess principles
    classical.py Hand-written tapered evaluation
  search/
    searcher.py       Negamax, alpha-beta, iterative deepening, quiescence
    tt.py             Transposition table
    ordering.py       Static exchange evaluation, killers, history
    time_manager.py   UCI limits and soft/hard time budgets
  uci.py         Protocol loop, debug commands
  epd.py         EPD test-suite parsing
  stats.py       Elo estimates and SPRT
  selfplay.py    Engine-versus-engine matches and labelled position collection
  __main__.py    Entry point for `python -m engine`

tests/
  test_bitboard.py   Bit operations and geometry tables
  test_board.py      FEN round-trips, Zobrist consistency, piece placement
  test_movegen.py    Attacks, generation, make/unmake, differential fuzzing
  test_perft.py      The correctness gate, split into fast and slow tiers
  test_eval.py       Colour symmetry, term direction, draw detection
  test_search.py     Invariants, tactics, mates, limits
  test_search_enhancements.py  Exchange evaluation, table bookkeeping, equivalence
  test_uci.py        Protocol handling, in-process and over real pipes
  test_uci_threading.py  Concurrency, stop, pondering, options
  test_stats.py      Elo conversions and SPRT decisions
  test_selfplay.py   EPD parsing, mate suite, match mechanics, weight sets
  test_smoke.py      Package import smoke test
  test_cpp_parity.py C++ engines against their Python tags (needs CHESS_ENGINE_CPP_DIR)
  test_tournament.py Tournament result bookkeeping

data/
  perft_*.epd        Perft positions with expected node counts
  mates.epd          Forced-mate positions with their solutions
  bench.json         Recorded benchmark baseline
  openings.epd       600 balanced openings for version tournaments

cpp/                 The C++ engines; see "The C++ engines" below
  core/              Shared library: board, movegen, eval, search, UCI shell
    generated/       Tables emitted from the Python modules (do not edit)
    version.hpp      What distinguishes each version
  app/main.cpp       Built once per version as chess-engine-<tag>
  tests/             GoogleTest unit tests

tools/
  perft_divide.py    Debugging tool: locates move generation bugs automatically
  run_stub.sh        UCI launcher and self-play wrapper
  bench.py           Fixed-depth node-count benchmark with a recorded baseline
  epdsuite.py        Runs an EPD suite and reports the solve rate
  selfplay.py        Self-play matches with Elo estimates and an SPRT verdict
  tune.py            Texel tuning of evaluation weights
  gen_cpp_tables.py  Emits cpp/core/generated/tables.hpp from the Python modules
  version_parity.py  Diffs each C++ version against its own Python tag over UCI
  tournament.py      Version-against-version tournaments through cutechess-cli
  tournament_plot.py Charts of a finished tournament (matplotlib)
  run_cpp.sh         UCI launcher for one C++ version
```

---

## Prerequisites

### Required

| Tool | Why |
|------|-----|
| **Python 3.12+** | Required by the package configuration; developed on Python 3.12. |

The engine itself has **zero runtime dependencies**. Everything in `src/engine/` is
written from scratch using only the standard library. This is deliberate: the point is to
understand the algorithms, not to call someone else's.

### Development dependencies

| Package | Why |
|---------|-----|
| **pytest** | Test runner. Parametrised tests make the perft suites data-driven. |
| **pytest-timeout** | Stops a hung search or infinite loop from freezing CI. |
| **python-chess** | **Test-only reference oracle.** A known-correct implementation to compare against. Never imported by engine code. See below. |
| **ruff** | Fast linter and import sorter. Catches unused variables, shadowed names, and style drift. |
| **mypy** | Static type checker, run in `--strict` mode. Bitboards, squares and pieces are all plain `int`s, so the type checker is the main defence against passing one where another is expected. |

### Why `python-chess` is a test dependency only

Move generation bugs are the single most common reason hobby engines fail, and they are
very hard to find by inspection. Having a known-correct implementation to diff against
turns "my perft count is wrong somewhere in millions of nodes" into "this exact position
is missing this exact move".

It is used to:

- cross-check the full legal move list at every ply of randomly played games,
- verify FEN output and attack bitboards,
- power the auto-bisect in `tools/perft_divide.py`,
- generate expected node counts for test data,
- check that the mate suite's positions and solutions are legal.

It is **never** imported by anything under `src/engine/`, so the engine remains entirely
self-written.

### Optional, for later phases

| Tool | Used in | Why |
|------|---------|-----|
| **Cute Chess** | Now, and phase 8 | Play against the engine by hand; later run automated engine-vs-engine matches. |
| **fastchess** | Phase 8 | Faster alternative for running thousands of self-play games with SPRT. |
| **PyTorch** | Beyond phase 9 | Training an NNUE network, if the project goes that far. |
| **CMake 3.20+ and a C++20 compiler** | Phase 10 | Building the C++ engines (GCC 13, Clang 16 and MSVC 2022 work). GoogleTest is downloaded at configure time. |

---

## Development commands

```bash
uv sync                                   # install dependencies
uv run pre-commit install --install-hooks -t pre-commit -t commit-msg
uv run pytest                             # tests
uv run ruff check . && uv run ruff format --check .   # lint
uv run mypy                               # type check
```

Commits follow [Conventional Commits](https://www.conventionalcommits.org/) (`feat:`, `fix:`, `test:`, ...).

The same tasks, and a few more, are available as `make` targets:

```bash
make sync          # install dependencies
make hooks         # install the pre-commit hooks
make test          # fast test tier
make test-slow     # deep perft and longer matches
make lint          # ruff
make typecheck     # mypy --strict
make check         # lint, typecheck, test and bench-check

make perft         # divide from the starting position
make perft-bisect  # compare against python-chess and locate any bug
make bench         # fixed-depth benchmark
make bench-check   # fail if the benchmark moved from its baseline
make tactics       # solve rate on the forced-mate suite
make selfplay      # self-play match with an SPRT verdict
```

### Measuring a change

The order matters. Cheap checks first, games last.

```bash
make bench-check    # seconds: did search behaviour change at all?
make tactics        # seconds: are tactics still solved?
make selfplay       # minutes: is it actually stronger?
```

Only the last one answers the question that matters, and it is the only one that can
say a change made things *worse*. `make selfplay` compares the engine with its own
default weights, so to measure something else, run the match runner directly:

```bash
uv run python tools/selfplay.py --pairs 50 --sprt --challenger data/tuned.json
```

If a change is meant to alter search behaviour, record the new benchmark baseline with
`uv run python tools/bench.py --save`.

To tune the evaluation weights, record labelled positions, fit them, then validate the
result with a match:

```bash
uv run python tools/selfplay.py --pairs 40 --depth 2 --record data/positions.txt
uv run python tools/tune.py data/positions.txt --out data/tuned.json
uv run python tools/selfplay.py --pairs 50 --sprt --challenger data/tuned.json
```

Tuning must always be validated by games: a weight set that lowers the tuner's error can
still lose a match.

For serious testing, use a real tournament manager:

```bash
cutechess-cli -engine cmd=./tools/run_stub.sh -engine cmd=/path/to/other \
    -each proto=uci tc=10+0.1 -games 1000 -sprt elo0=0 elo1=5 alpha=0.05 beta=0.05
```

Add an opening file with `-openings`, otherwise many games will repeat each other and
the SPRT result will be misleading.

---

## The C++ engines

`cpp/` builds one UCI binary per playable tag, `chess-engine-v3.5` to
`chess-engine-v8.1`, from one shared source tree. Each reproduces its own Python tag:

| Version | Plays by | bench (default depth) |
|---------|----------|-----------------------|
| v3.5 | best material after one ply, random among ties | perft 3: 199,466 |
| v4 | best classical evaluation after one ply, random among ties | perft 3: 199,466 |
| v5 | alpha-beta, quiescence, iterative deepening, time management | 225,394 |
| v6 | + transposition table, SEE/killer/history ordering, null move, LMR | 28,499 |
| v7 | v6 search plus a persistent root move list; worker thread, `ponder`, `searchmoves` | 28,499 |
| v8 | same engine as v7 (v8 added the Python tuning tools) | 28,499 |
| v8.1 | v7 plus the pre-port fixes and a 16-byte TT entry | 28,499 |

v6, v7, v8 and v8.1 play almost the same chess. Only TT sizing and root ordering
of ties differ, so a tournament should show them within noise of each other.

```bash
make cpp-build        # cpp/build/release/bin/chess-engine-<tag>
make cpp-test         # GoogleTest, then pytest parity against every Python tag
make parity-full      # deeper parity: perft, d/eval along games, bench, go depth/nodes
make cpp-bench        # bench every version
make cpp-tactics      # forced-mate suite on the C++ v8.1
make tournament       # round robin of all versions through cutechess-cli
make cpp-debug        # debug build with AddressSanitizer and UBSan
tools/run_cpp.sh v8.1 # play one version in a GUI
```

ThreadSanitizer cannot share a build with ASan, so it has its own preset (GCC or Clang;
the sanitizers are not run in CI):

```bash
cd cpp && cmake --preset tsan && cmake --build --preset tsan -j && ctest --preset tsan
```

**How parity is kept.** Values that C++ cannot re-derive bit for bit are generated from
the Python modules into `cpp/core/generated/tables.hpp`: the Zobrist keys (Python's
Mersenne Twister), the mobility curves (Python's round-half-to-even) and the LMR table
(floating-point `log`). `tools/gen_cpp_tables.py --check` runs in pre-commit and CI.
Move generation order is identical and move ordering is a stable sort, because ties in
ordering change node counts. Floor division of negative numbers is ported explicitly.

`tools/version_parity.py` extracts each tag with `git archive` and drives the tag's
Python engine and the matching binary side by side. It compares:

- perft divides
- `d` and `eval` along seeded random games
- `bench` per-position nodes and moves
- every `info` line of `go depth N` (minus timing)
- `go nodes N` for v8.1

TT and history state carry over between searches, as in a game. v3.5 and v4 pick
randomly among tied moves, so for them the move must be one of the tied best.

**What is shared.** Chess behaviour is faithful to each tag. The protocol shell is
v8.1's for every version: a worker thread, a `stop` that always works, `bestmove` held
back during `go infinite`, exact `go nodes`, and the position restored after an aborted
search. That way no version hangs a tournament.

```bash
uv run python tools/tournament.py --versions v5 v6 v8.1 --games 40 --tc 5+0.05
uv run python tools/tournament.py --gauntlet v8.1 --depth 5
uv run python tools/tournament.py --versions v8.1 --python-tags v8.1   # C++ vs Python
```

Tournaments write PGN, the cutechess log and standings to `tournaments/<run>/`, where
`<run>` is `<date>_<time>_<format>_<engines>_<limit>`, so a listing sorts by date and says
what was played:

```
2026-12-14_153000_roundrobin_v3.5-to-v8.1_tc10+0.1
2026-12-14_160500_gauntlet_v8.1-vs-v3.5-to-v8_depth5
2026-12-14_171200_sprt_v6-vs-v8.1_tc10+0.1
```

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
for pair in "v3.5 v4" "v4 v5" "v5 v6" "v6 v7" "v7 v8" "v8 v8.1"; do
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

---

## Testing strategy

The fast tier runs by default; the slow tier contains deeper perft cases and is run
separately.

```bash
uv run pytest          # 474 fast tests
uv run pytest -m slow  # 35 slow tests
```

Four kinds of test carry most of the weight:

**Perft.** Counting leaf nodes in the move tree and comparing against published values.
A single wrong, missing or extra move anywhere in the tree changes the count.

**Differential testing.** Random games are played out, comparing the full legal move
list, FEN and Zobrist key against python-chess at every ply.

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
This avoids enum lookups in hot loops and maps directly onto the C++ port.

**Masking every left shift.** Python integers are arbitrary-precision, so shifted bits
past square 63 do not fall off the board. Every bitboard left shift is masked to 64 bits.

**Pseudo-legal generation plus filtering.** Generate moves by piece movement rules,
then make each move and reject it if it leaves the king in check. This is slower than
pin-aware generation but simpler to verify.

**Make/unmake rather than copy-make.** Moves mutate the position and an undo stack
restores it. This supports incremental evaluation updates and the planned C++ port.

**Classical ray-scan sliders first.** Sliding attacks use clear ray scans before any
faster implementation replaces them behind the same interface.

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

**Magic bitboards** — A multiplication-and-lookup technique planned to replace the
current ray scans for sliding-piece attacks.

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
