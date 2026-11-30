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
tapered evaluation is in place, and an alpha-beta search with quiescence drives a UCI
engine that loads in any chess GUI. It finds mates, wins hanging material and no longer
hangs pieces in exchanges. It is slow — roughly 10k nodes per second in Python — so it
searches only about 5 ply in a few seconds.

---

## Table of Contents

- [Quick start](#quick-start)
- [What this project is building](#what-this-project-is-building)
- [Roadmap and progress](#roadmap-and-progress)
- [Project layout](#project-layout)
- [Prerequisites](#prerequisites)
- [Development commands](#development-commands)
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

The match runs the two configured engines for 10 games. Override either engine's name,
command, or protocol with `ENGINE1_NAME`, `ENGINE1_CMD`, `ENGINE1_PROTO` and the
corresponding `ENGINE2_*` variables. For example:

```bash
ENGINE2_CMD=/path/to/other-engine ./tools/run_stub.sh selfplay
```

By default, both engines use this project's `run_stub.sh` command and the UCI protocol.
The PGN is saved to a timestamped `selfplay-YYYYMMDD-HHMMSS.pgn` file.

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
| 6 | Search enhancements (TT, move ordering, null move, LMR) | Not started |
| 7 | Full UCI (threading, `stop`, `info` output, options) | Not started |
| 8 | Strength testing and tuning (SPRT, Texel tuning) | Not started |
| 9 | NNUE seams (interface only, no neural network) | Not started |
| 10 | C++ port | Not started |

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

### What comes next

**Phase 6** adds the four highest-value search improvements: a transposition table, much
better move ordering, null-move pruning, and late move reductions. Everything else is
deliberately out of scope.

**Phases 7-10** complete the UCI layer, measure strength properly with self-play, define
the NNUE interface, and port the whole thing to C++.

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
    terms.py     Every tunable weight, as (midgame, endgame) pairs
    psqt.py      Piece-square tables, generated from chess principles
    classical.py Hand-written tapered evaluation
  search/
    searcher.py       Negamax, alpha-beta, iterative deepening, quiescence
    time_manager.py   UCI limits and soft/hard time budgets
  uci.py         Protocol loop, debug commands
  __main__.py    Entry point for `python -m engine`

tests/
  test_bitboard.py   Bit operations and geometry tables
  test_board.py      FEN round-trips, Zobrist consistency, piece placement
  test_movegen.py    Attacks, generation, make/unmake, differential fuzzing
  test_perft.py      The correctness gate, split into fast and slow tiers
  test_eval.py       Colour symmetry, term direction, draw detection
  test_search.py     Invariants, tactics, mates, limits
  test_uci.py        Protocol handling, in-process and over real pipes
  data/*.epd         Perft positions with expected node counts

tools/
  perft_divide.py    Debugging tool: locates move generation bugs automatically
```

---

## Prerequisites

### Required

| Tool | Why |
|------|-----|
| **Python 3.11+** | `int.bit_count()` (3.10+) for fast population counts, and modern typing syntax. Developed on 3.12. |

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
- generate expected node counts for test data.

It is **never** imported by anything under `src/engine/`, so the engine remains entirely
self-written.

### Optional, for later phases

| Tool | Used in | Why |
|------|---------|-----|
| **Cute Chess** | Now, and phase 8 | Play against the engine by hand; later run automated engine-vs-engine matches. |
| **fastchess** | Phase 8 | Faster alternative for running thousands of self-play games with SPRT. |
| **PyTorch** | Beyond phase 9 | Training an NNUE network, if the project goes that far. |
| **CMake + a C++20 compiler** | Phase 10 | Building the ported engine. |

---

## Development

```bash
uv sync                                   # install dependencies
uv run pre-commit install --install-hooks -t pre-commit -t commit-msg
uv run pytest                             # tests
uv run ruff check . && uv run ruff format --check .   # lint
uv run mypy                               # type check
```

Commits follow [Conventional Commits](https://www.conventionalcommits.org/) (`feat:`, `fix:`, `test:`, ...).

---

## License

[MIT](LICENSE)
