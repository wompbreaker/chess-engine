# UCI Chess Engine With Computer Vision Support

[![CI](https://github.com/wompbreaker/chess-engine/actions/workflows/ci.yml/badge.svg)](https://github.com/wompbreaker/chess-engine/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python](https://img.shields.io/badge/python-3.12%2B-blue)

A UCI chess engine written from scratch in Python, built as a learning project, with a planned port to C++ once the design is proven correct.

**Current state:** legal move generation is complete and verified by perft, and the
engine speaks UCI well enough to load in a chess GUI. It plays legal chess with no thinking whatsoever. There is no real search yet — that is the next milestone.

---

## Table of Contents

- [Quick Start](#quick-start)
- [Overview](#overview)
- [Roadmap and progress](#roadmap-and-progress)
- [Development](#development)
- [Changelog](./CHANGELOG.md)
- [License](#license)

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

The match runs the current engine against the project specified by `engine2_path` in
`tools/run_stub.sh` for 10 games. Set that path to the other engine project before
running. The PGN is saved to a timestamped `selfplay-YYYYMMDD-HHMMSS.pgn` file.

---

## Overview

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
| 5 | Core search (negamax, alpha-beta, quiescence, time management) | **Not started** |
| 6 | Search enhancements (TT, move ordering, null move, LMR) | **Not started** |
| 7 | Full UCI (threading, `stop`, `info` output, options) | **Not started** |
| 8 | Strength testing and tuning (SPRT, Texel tuning) | **Not started** |
| 9 | NNUE seams (interface only, no neural network) | **Not started** |
| 10 | C++ port | **Not started** |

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
(`d`, `eval`, `perft`, `bench`). `go` currently picks the move that maximises material
after one ply.

**Phase 4** introduces the `Evaluator` protocol — the seam that NNUE will later plug
into — and a classical tapered evaluation built from material, piece-square tables, pawn
structure, mobility, and king safety.

### What comes next

**Phase 5** is the first real search: negamax with alpha-beta pruning, iterative
deepening, and quiescence search. This is where the engine stops hanging pieces and
starts playing recognisable chess.

**Phase 6** adds the four highest-value search improvements: a transposition table, move
ordering, null-move pruning, and late move reductions. Everything else is deliberately
out of scope.

**Phases 7-10** complete the UCI layer, measure strength properly with self-play, define
the NNUE interface, and port the whole thing to C++.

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
