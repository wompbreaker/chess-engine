# NNUE design

How a small neural network will replace the hand-written evaluation: the network, its file, how it
is trained, and how it plugs into the engine. The numbers for data and training are starting points.
The network, the file format and the interface are decided.

## Summary

| Topic | Decision |
|---|---|
| Input | 768 features (own or enemy piece, 6 types, 64 squares), seen from both sides |
| Network | (768 → 128) × 2 → 1, squared clipped ReLU (SCReLU) |
| Numbers | 16-bit integers, `QA` = 255, `QB` = 64, output scale from the file |
| Trainer | [bullet](https://github.com/jw1912/bullet) (MIT licence), on a GPU in Google Colab |
| Data | Our own self-play, generated on GitHub runners, stored as `FEN \| score \| result` |
| In the engine | `NnueEvaluator` behind `Evaluator`; the network is compiled in, `EvalFile` replaces it |
| Accepted when | It beats the hand-written evaluation in an SPRT with bounds [0, 10] at 2+0.02 |

## The network

Each side has its own view of the board. For a view, a piece on a square is one feature:

```
index = 384 * (piece is the enemy's) + 64 * piece type + square
```

Piece types run from pawn (0) to king (5) and A1 is square 0, as in `src/types.hpp`. Black's view
flips the board vertically (`square ^ 56`), so both sides see their own pieces moving up. This is
bullet's `Chess768` input.

The first layer turns each view into 128 numbers, its *accumulator*, with the same weights for both
views. The output layer reads the accumulator of the side to move first and the opponent's second,
so the score is from the side to move's point of view, as `Evaluator` requires.

**Why not HalfKP or king buckets?** They have separate weights for each king position, or group of
positions, and so need much more data. They also need a full recomputation when a king changes
bucket. With 768 inputs, every move changes only two to four features. King buckets are the natural
next step once there is more data.

**Why 128?** It is the size in bullet's basic example, fast to evaluate, and it cannot overflow (see
below). A larger layer is a later experiment with its own SPRT.

## Integer arithmetic

Training uses floating point. The engine uses integers, so every CPU and compiler gets the same
score and node counts stay reproducible.

| Weights | Type | Scale |
|---|---|---:|
| First layer, weights and biases | `int16` | 255 |
| Output weights | `int16` | 64 |
| Output bias | `int16` | 255 × 64 |

```
sum    = Σ clamp(a, 0, 255)² * w        over the 256 accumulator values
score  = (sum / 255 + bias) * scale / (255 * 64)
```

Both divisions truncate toward zero, as in bullet's reference code.

The trainer clips weights to ±1.98, which rules out overflow:

- **Accumulator:** at most 32 pieces and a bias of 505 each give 16,665, within `int16`.
- **`clamp(a) * w`:** at most 255 × 127 = 32,385, within `int16`. AVX2 can therefore multiply 16
  values at once and add them in pairs with a second multiplication by `clamp(a)`.
- **Sum:** at most 255² × 127 × 256 ≈ 2.114 billion, just within `int32`. A larger layer loses this
  guarantee.
- **Last step:** the multiplication by the scale can pass the limit of `int32`, so it uses `int64`.

The loader rejects a file whose weights break these limits, so it never has to be checked in the
search.

## Network file

Little-endian: a 32-byte header, then bullet's `quantised.bin` unchanged.

| Offset | Type | Content |
|---:|---|---|
| 0 | 4 bytes | `CENN` |
| 4 | `uint32` | Format version, 1 |
| 8 | `uint32` | Accumulator size, 128 |
| 12 | 3 × `uint16` | `QA`, `QB`, output scale from 1 to 1000 |
| 18 | `uint16` | 0 |
| 20 | `uint32` | Number of bytes after the header |
| 24 | `uint64` | FNV-1a hash of those bytes |
| 32 | `int16[768][128]` | First layer weights, all 128 for feature 0 first |
| | `int16[128]` | First layer biases |
| | `int16[256]` | Output weights, side to move first |
| | `int16` | Output bias |
| | | Padding to a multiple of 64 bytes, which bullet adds |

That is 197,440 bytes after the header. `tools/nnue.py` adds the header. The loader
checks every header field, the size and the hash.

## In the engine

The search does not change. `src/eval/evaluator.hpp` already has the calls that are needed:

| Call | What `NnueEvaluator` does |
|---|---|
| `reset(pos)` | Computes both accumulators from the board and empties the stack |
| `on_make(pos, move)` | Pushes a stack entry with the features that change, without computing yet |
| `on_unmake(pos, move)` | Pops it |
| `evaluate(pos)` | Computes the entries still missing, then the output layer |

- **Computing late saves work.** The search makes many moves that it never evaluates: illegal ones,
  pruned ones, and those that give check.
- **`on_make` runs after the move**, so the captured piece comes from `pos.history().back()`.
- **Null moves need nothing.** They change no piece, and the side to move only decides which
  accumulator is read first.
- **An aborted search** takes its moves back through `on_unmake`, so the stack stays correct.
- **The stack** has a fixed size, from the limit of `MAX_PLY` plies.
- **Drawn material** still scores 0, through the existing `is_insufficient_material`.
- **The score is clamped** well below the mate scores.

CMake compiles a network from `networks/` into the binary as the default, so any commit can be
built and matched with `tools/engines.py` without a separate file. The UCI option `EvalFile` loads
another file, selects the hand-written evaluation with the value `classical`, and goes back with
`built-in`. If a file cannot be loaded, the engine says
so in an `info string` and keeps the current evaluation. `bench` uses the selected evaluation too.

The output layer has a plain C++ version and an AVX2 version that gives the same integers. The plain
one stays for other CPUs. The accumulator updates are simple loops that compilers vectorise.

## Training data

The data comes only from this engine's own games. The network is then entirely this project's work,
and there are no licence questions. The price is strength: it learns from the hand-written
evaluation plus search. Public data from stronger engines is an option for a later network.

- **Games:** 8 or 9 random opening plies, then 5,000 nodes a move for both sides. Openings that
  score more than 400 centipawns for one side are replaced.
- **End of a game:** the rules, a mate score, 2,000 centipawns or more for the same side four plies in
  a row (a win), or 400 plies (a draw). In 700 test games, all 2,090 positions with a score of 1,500
  or more were won by the side ahead.
- **Kept positions:** not in check, best move neither a capture nor a promotion, no mate score, no
  duplicate.
- **Format:** one line each, `<FEN> | <score> | <result>`, both from White's point of view, the
  score in centipawns and the result as `1.0`, `0.5` or `0.0`. The training program converts and
  shuffles it. Text is larger than a binary format but easy to check, and it can be reused for
  other networks.
- **Amount:** 20 to 30 million positions for the first network. A game gives about 84, so that is
  240,000 to 360,000 games. Four threads of a Core i5-10400F make about 5.5 million positions an
  hour.
- **Where:** the workflow `datagen.yml` on ten GitHub runners, like the SPRTs. Their speed has to be
  measured in a short run first.
- **Held out:** every 20th game, whole games only, to notice overfitting. The training data
  leaves out every position that is also held out.
- **Repeatable:** a game depends only on the seed, its number and the node limit, so the same commit
  and settings always give the same data.
- **Provenance:** `run.json` has the commit, settings, seed, number of positions and checksums, and
  is kept with the network. The data itself is not tracked in git.

## Training

`training/` has a small Rust program around bullet, with the bullet commit in `Cargo.toml`, and the
notebook `train.ipynb` that runs it on Google Colab. It starts from bullet's basic example: AdamW,
and a target that mixes the search score with the game result.

- **Length:** 40 passes over the data. The example's schedule shows the network about 4 billion
  positions, which would repeat our data more than 130 times.
- **Learning rate:** from 0.001 down to 0.0000025 along a cosine.
- **Target:** half search score, half game result. The best share is not known. The errors of
  networks with different shares cannot be compared, only their games.
- **Held-out error:** bullet does not measure one. After the training, the program computes the
  error of every pass with the quantised weights and the engine's integer arithmetic, on the
  held-out positions and on as many training positions. It keeps the pass with the lowest held-out
  error.
- **Shuffling** is the same every time. `bullet-utils` is not used, because it shuffles differently
  every time and skips lines it cannot read.
- **Provenance:** `training.json` has the settings and all errors. It is kept with the network and
  the `run.json` of the data.

A lower error does not prove a stronger engine. Only the SPRT decides.

## The first network

`networks/first/` has the network with the records of its training and data. `commit.txt` names the
commit it was trained with.

- **Error on the held-out games:** from 0.02581 after the first pass to 0.02552 after pass 36, which
  was kept. It hardly falls after the fifth pass.
- **Against the hand-written evaluation:** on 32,575 positions of 400 other games, the mean squared
  error against the result of the game is 0.0922, and 0.1030 for the hand-written evaluation, each
  with its best scale.
- **Output scale 240:** with 400, as in training, the scores are 1.66 times as large as those of the
  hand-written evaluation. The pruning margins of the search were chosen for its scores.

## Checks

- Incremental and freshly computed accumulators are identical after every move and take-back of
  random games, including castling, en passant and promotions.
- A position and its colour mirror get the same score.
- The AVX2 and plain versions give identical scores.
- Scores match an independent calculation from the same file.
- Damaged, truncated and wrong files are rejected.
- The SPRT against the hand-written evaluation. If the network loses, the hand-written evaluation
  stays the default.

## Order of work

1. The data generator (#58).
2. `NnueEvaluator`, tested with a random network while the data is generated (#60).
3. The first network (#59), then the SPRT.
