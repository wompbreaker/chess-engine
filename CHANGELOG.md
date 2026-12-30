# Changelog

All notable changes to this project, grouped by development phase.

Phases follow the roadmap in [README.md](README.md). Each entry records what was added,
why it was needed, and how it was verified.

---

## [v9] — C++ only, with a neural network

Development continues in C++ alone, for strength and speed rather than parity with Python.
Apart from the neural network, the search changes, the fixes and the use of `go movetime` described
below, the engine plays as v8.1 did.

v9 scored 96% against v8.1: +569 Elo, 95% interval [+526, +623], after 1,000 games at 5+0.05 (942
wins, 43 draws, 15 losses). The games are in `results/2026-12-29/`.

Against Stockfish 17.1 with limited strength, v9 rates about 3010 Elo, 95% interval [2990, 3030],
after 800 games at 120+1 against the limits 2900, 3000, 3100 and 3190. The limits are approximate
CCRL Blitz ratings, and the interval covers only the luck of the games.

### Stronger search
- **Reverse futility pruning.** With at most six plies left, a node outside the principal
  variation is cut off when its static evaluation beats beta by 80 centipawns for each ply
  left. It is not used in check or against mate scores. Bench goes from 28,499 to 19,045 nodes
  at the default depth and from 2,529,702 to 1,255,422 at depth 10. One of the 24 mates in the
  mate suite now needs depth 6 instead of 4. An SPRT with bounds [0, 10] accepted it: +61.5 Elo,
  95% interval [+57, +66], after 15,000 games at 2+0.02 against the previous main (6548 wins,
  4532 draws, 3920 losses).
- **Futility pruning.** In the same nodes, when the static evaluation is at least 100 centipawns
  below alpha, quiet moves that give no check are skipped once one move has been searched. In a
  depth 9 bench, none of about 15,300 sampled skips would have raised alpha in a search without
  this pruning. Bench goes from 19,045 to 15,848 nodes at the default depth and from 1,255,422 to
  771,011 at depth 10. The mate suite gives the same results. An SPRT with bounds [0, 10]
  accepted it: +42.5 Elo, 95% interval [+38, +47], after 15,000 games at 2+0.02 against the
  previous main (6005 wins, 4817 draws, 4178 losses).
- **History penalties.** When a quiet move causes a cutoff, the quiet moves searched before it now
  lose history score. Every update also takes away a share of the old score, which replaces the
  halving of the whole table. On positions from an SPRT, searches need 8% fewer nodes to reach
  depth 10 (400 positions) and 10% fewer to reach depth 12 (160 positions). Bench goes from 15,848
  to 15,780 nodes at the default depth and from 771,011 to 766,755 at depth 10. An SPRT with
  bounds [0, 10] accepted it: +74.6 Elo, 95% interval [+70, +79], after 15,000 games at 2+0.02
  against the previous main (6744 wins, 4684 draws, 3572 losses).
- **Late move pruning.** With two to six plies left, outside the principal variation and not in
  check, a node searches 8 + depth² quiet moves and skips the later ones unless they give check.
  When the static evaluation has not risen since the side last moved, it searches half as many. A
  first version, with lower limits that ignored the evaluation and applied at one ply left too,
  lost 78.8 Elo in an SPRT and was dropped. Depth 10 searches of 1,000 positions from an SPRT take
  17% less time. Bench goes from 15,780 to 14,747 nodes at the default depth and from 766,755 to
  621,644 at depth 10. The mate suite gives the same results. An SPRT with bounds [0, 10] accepted
  it: +21.8 Elo, 95% interval [+17, +26], after 15,000 games at 2+0.02 against the previous main
  (5551 wins, 4840 draws, 4609 losses).
- **Hash table in quiescence.** Quiescence search, which visits most of the nodes, now reads and
  writes the transposition table at depth 0. It cuts off on a stored score, tries the stored move
  first, and never replaces a main search result for the same position. Nodes that end by standing
  pat skip the table, because looking there costs more than it saves. Depth 9 searches of 1,000
  positions from an SPRT need 8.4% fewer nodes and about 1% less time; a depth 12 bench takes 10%
  less. Bench goes from 14,747 to 7,226 nodes at the default depth and from 621,644 to 523,162 at
  depth 10. The mate suite gives the same results. An SPRT with bounds [0, 10] accepted it
  together with the hash prefetching below: +23.1 Elo, 95% interval [+19, +28], after 15,000 games
  at 2+0.02 against the version with late move pruning (5516 wins, 4963 draws, 4521 losses).
- **Continuation history.** The history score of a quiet move now also counts how well it did after
  the opponent's last move, and after this side's move before that. In depth 9 searches of 1,000
  positions from an SPRT, 1.11 quiet moves instead of 1.28 fail before another one causes a cutoff.
  The extra lookups cost more time than that saves: over 48 games, depth 8 searches need 2% fewer
  nodes and about 5% more time. Bench stays at 7,226 nodes at the default depth and goes from
  523,162 to 495,814 at depth 10. The mate suite gives the same results. An SPRT with bounds
  [0, 10] accepted it: +12.6 Elo, 95% interval [+8, +17], after 15,000 games at 2+0.02 against the
  previous main (5316 wins, 4910 draws, 4774 losses).
- **History-guided reductions.** A late move is reduced by one ply less for every 4096 points of
  history score, and by one more for every 4096 below zero, up to two plies either way. In depth 10
  searches of 1,000 positions from an SPRT, without this change, about 3% of the reduced moves
  above 4096 points raised alpha, against about 0.4% of those just below zero. Over 48 games,
  depth 8 searches need 4.5% fewer nodes and about 5% less time. Bench stays at 7,226 nodes at the
  default depth and goes from 495,814 to 510,842 at depth 10. The mate suite gives the same
  results. An SPRT with bounds [0, 10] accepted it: +10.3 Elo, 95% interval [+6, +15], after 15,000
  games at 2+0.02 against the version with continuation history (5291 wins, 4864 draws, 4845
  losses).
- **Aspiration windows.** From depth 5 on, an iteration first searches a window of 20 centipawns on
  each side of the previous score. When the score falls outside, that side is widened by twice as
  much each time, and it is opened completely past 800 centipawns or for a mate score. Over 48
  games, depth 8 searches need 10% fewer nodes and 10 to 20% less time. Bench stays at 7,226 nodes
  at the default depth and goes from 510,842 to 496,901 at depth 10. The mate suite gives the same
  results. An SPRT with bounds [0, 10] accepted it: +32.2 Elo, 95% interval [+28, +37], after 15,000
  games at 2+0.02 against the version with history-guided reductions (5639 wins, 5108 draws, 4253
  losses).

### Neural network evaluation
- **The first trained network is the default evaluation.** It learned only from this engine's own
  games and is compiled in, from `networks/first/`. `EvalFile` also accepts `classical` for the
  hand-written evaluation and `built-in` to go back. The output scale is stored in the network file:
  240 instead of the 400 of the training, because the pruning margins were chosen for the smaller
  scores of the hand-written evaluation. Bench goes from 7,226 to 9,291 nodes at the default depth
  and from 496,901 to 663,972 at depth 10. An SPRT with bounds [0, 10] accepted it: +263.3 Elo, 95%
  interval [+257, +270], after 15,000 games at 2+0.02 against the hand-written evaluation (11334
  wins, 1930 draws, 1736 losses).

### Fixed
- **Null-move pruning no longer passes twice in a row.** The second pass brought back the same
  position, which counts as a repetition, so the opponent could answer any pass with a draw
  score. In a depth 10 bench, none of the 292 null moves with beta above 0 and at least seven
  plies left caused a cutoff. Bench at the default depth is still 28,499 nodes; at depth 10 it
  goes from 2,517,954 to 2,529,702. The effect on strength has not been measured.

### Faster
- **Magic bitboards** replace the ray scans for bishops, rooks and queens (#49). The search
  visits the same nodes 21% faster and perft runs 13% faster. Mean of five runs on an
  i5-10400F, GCC 15.2:

  | Nodes per second | Ray scan | Magic |
  |---|---:|---:|
  | bench, depth 10 | 1,825,949 | 2,213,089 |
  | perft 6, start position | 26,429,431 | 29,993,441 |
  | perft 5, Kiwipete | 26,677,828 | 30,288,304 |

- **A move picker** finds the next move when it is needed instead of sorting the whole list, and
  evaluates an exchange only when its capture comes up. The search visits the same nodes 8 to
  10% faster.
- **Evaluation** looks up each piece's attacks once instead of twice, and `Position` keeps the
  material and piece-square total as moves are made. `unmake_move` restores that total and the
  keys instead of recomputing them. The search visits the same nodes about 20% faster, and perft
  runs 18% faster.
- **Huge memory pages** for the transposition table on Linux: 1 to 3% faster.
- **Hash prefetching** starts loading the table entry of a position as soon as the move is made.
  The search visits the same nodes about 2% faster. It gained nothing before quiescence used the
  table.
- **Builds target `x86-64-v3`** on x86, which is about 9% faster and needs a CPU with AVX2 and
  BMI2. The new CMake option `CE_ARCH` selects another CPU and replaces `CE_NATIVE`.

### Changed
- **One engine, at the top level.** `cpp/` became `src/` and `tests/`. The version switches,
  the v5 searcher and the one-ply players are gone; v3.5 to v8.1 stay buildable from the tag
  `cpp-v3.5-v8.1`.
- **The Python engine moved to `python/`** and is frozen.
- **`go movetime` uses all of its time.** It used to start no new depth after half of it, as on
  a clock, although the rest was lost.
- **Checkmate beats the fifty-move rule** when it comes on the last move, as the rules say. The
  search used to call it a draw.
- **Tables are ordinary C++.** They are no longer generated from Python. The weights are in
  `src/eval/weights.hpp`, and late move reductions come from their formula.
- **Input handling no longer imitates Python:** plainer error messages and strict decimal
  numbers. A FEN with a negative or absurd move counter is rejected, and an en passant square
  with no pawn to capture is ignored. `d` prints `in check: yes` or `no`.
- **`tools/` no longer needs the Python engine.** `epdsuite.py` and `perft_divide.py` drive
  the engine over UCI, and `make-openings` uses python-chess to generate positions.
- **CI is C++ only:** Ubuntu and Windows builds, ASan with UBSan, ThreadSanitizer, and
  clang-format. The parity checks and all Python jobs are gone.

### Added
- **`tools/engines.py`** builds the engines of any tag or commit and records how.
- **7500 openings for SPRTs** in `data/openings_sprt.epd`, scored at depth 8. An SPRT now uses
  them by default and refuses to play more games than they allow. `make-openings` can search
  deeper, run several engines at once and leave out the openings of another file.
- **An SPRT workflow on GitHub** (`sprt.yml`), started by hand, plays two commits against each
  other on ten runners. `tournament.py combine` joins the parts and applies the SPRT.
- **Matches against Stockfish** with limited strength. `stockfish-2400` is an entrant of
  `tournament.py`, and the workflow `stockfish.yml` plays several limits on GitHub. `combine` no
  longer needs `--sprt`.
- **A training data generator** for the neural network. `datagen` plays the engine against itself
  from random openings and writes quiet positions with their score and the result of the game. The
  same settings give the same data with any number of threads. The workflow `datagen.yml` runs it on
  ten GitHub runners, and `tools/datagen.py` combines the parts and removes duplicates.
- **Neural network evaluation** (`NnueEvaluator`), with the new UCI option `EvalFile` to load
  another network. The accumulators are updated from move to move and only computed when a position
  is evaluated. The output layer has a plain and an AVX2 version with identical results.
  `tools/nnue.py` makes network files.
- **`run.json`** in every tournament run: commits, checksums, compiler, machine and command.
- **`results/`** tracks the matches between versions.
- **A Clang build in CI**, with a `clang` preset to run it locally. The tests are now linked
  with link-time optimisation like the engine, which Clang needs.
- **A nightly deep perft** (`make perft-deep`) of 5.4 billion nodes, from
  `data/perft_deep.epd`. It can also be started by hand.
- **Compiler caching in CI** for the Linux jobs.
- **The training program** for the network, in `training/`, built on bullet. It runs on Google Colab
  with `train.ipynb` and also measures the error on the held-out games, which bullet does not do. On
  1,975 positions and an untrained network, that error matches the one from the engine's own scores.

### Verified
- Before the search changes, 648 searches at depths 4 and 8, on positions from match games with
  their move histories and on the mate suite, gave the same output as the v8.1 binary (scores,
  nodes and lines). Bench was still 28,499 nodes, at the same speed.
- All 62 C++ tests pass in the release, Clang, ASan with UBSan, and ThreadSanitizer builds, and
  perft agrees with python-chess. The mate suite is 23/24 at depth 4 and 24/24 at depth 8: the
  pruning and the network find one mate in two later than v8.1 did.
- The Python engine passes all its tests from `python/`, including the slow ones.

---

## [cpp-v3.5-v8.1] — Phase 10: C++ port of every version

Every playable tag, v3.5 to v8.1, is ported to C++ as its own UCI binary. All seven are
built from one shared source tree in `cpp/`, so the versions can play each other and show
what each phase was worth.

### Added
- **`cpp/`:** a CMake/C++20 build of `chess-engine-v3.5` ... `chess-engine-v8.1`. A shared
  core (board, movegen, classical eval, the v5 and v6 searchers, TT, ordering, time
  manager, UCI shell) sits behind per-version traits in `cpp/core/version.hpp`.
- **`tools/gen_cpp_tables.py`:** emits the Zobrist keys, PSQTs, eval terms, mobility curves
  and LMR table from the Python modules, because Python's RNG, rounding and `log` cannot be
  re-derived bit for bit. A `--check` mode runs in pre-commit and CI.
- **`tools/version_parity.py`** and `tests/test_cpp_parity.py`: extract each tag with
  `git archive` and diff its Python engine against the matching binary. They compare perft,
  `d`/`eval` along random games, bench, every `go depth` info line, and `go nodes` for v8.1.
- **`tools/tournament.py`:** round robins, gauntlets and SPRT matches between versions
  (and optionally the original Python engines) through cutechess-cli, with standings from
  `engine.stats`. `data/openings.epd` holds 600 balanced openings, played in file order
  with colours reversed, so a 1000-game match never repeats one. Each run's directory is
  named for its date, format, engines and search limit.
- **`tools/tournament_plot.py`:** `plots.png` after every tournament (Elo, wins/draws/losses,
  head to head, how games ended), and `tournament.py plot <dir>` to redraw a run. matplotlib
  joins the `dev` dependency group.
- **`tournament.py progression <dirs>`:** chains two-engine matches (v4 vs v3.5, v5 vs v4,
  ...) into a chart of each release's gain and the running total, with 95% intervals
  scored by colour-reversed pairs, plus the same numbers as a Markdown table.
- `tools/run_cpp.sh`, `epdsuite.py --engine`, Makefile targets (`cpp-build`, `cpp-test`,
  `parity`, `tournament`, ...), and a CI job building and testing on Ubuntu (GCC) and
  Windows (MSVC).

### Behaviour per version
- Each binary keeps its tag's chess behaviour, options and output formats. This includes
  v6's per-iteration root regeneration against v7's persistent root list, v6–v8's 32-byte
  TT sizing, and the one-ply versions' random tie-break (seedable through a hidden `Seed`
  option).
- The v8.1 protocol fixes apply to every version, so none can hang a tournament: a worker
  thread, an always-working `stop`, `bestmove` held for `go infinite`, exact `go nodes`,
  and unwinding after an aborted search.
- With a single legal move, a clock-limited search (`wtime`/`btime`, `movetime`, or bare
  `go`) stops after depth 1 instead of spending its budget, in every searching version
  and in the Python engine. `go depth`, `go nodes`, `infinite` and pondering still run to
  their limit. This is a deliberate difference from the Python tags, which do not have it;
  the parity checks only use depth and node limits, so they do not cover it.
- Malformed input cannot corrupt a binary: a castling right whose king or rook is not on
  its home square is dropped when the FEN is read (the Python tags crash there), numbers
  past int64 in `setoption`, `perft` and `bench` saturate (Hash still clamps to 1024, as in
  Python), and the hidden `Seed` option stops a running search before re-seeding.

### Verified
- `make parity-full` passes for all seven versions.
- GoogleTest passes in release and under ASan/UBSan (`make cpp-debug`), and under
  ThreadSanitizer (the `tsan` CMake preset, see the README). Both sanitizer runs were done
  locally; CI runs only the release build.
- Speed on the bench positions: about 17k → 0.9–3M nodes per second in search, and
  0.29M → 50M in perft.

---

## [v8.1] — Pre-port correctness fixes

Fixes found in an architecture review and a follow-up code review, made in Python first
so the C++ port starts from a known-good reference. Apart from exact node limits, none
of them changes what the search concludes.

### Fixed
- **A `stop` or `ponderhit` sent straight after `go` could be lost.**
  - The worker thread cleared the stop flag when its search began, so a `stop`, `quit`
    or `go` arriving before that point was overwritten and a `go infinite` kept running.
    `stop_search` then gave up after ten seconds and abandoned the live thread, leaving
    two searches sharing one `Searcher`.
  - `ponderhit` was delivered to the search's `TimeManager`, which the worker had not
    created yet, so an early `ponderhit` left the search pondering forever.
  - Each search now gets its own stop and ponderhit events, created on the main thread
    before the worker starts. The time manager polls the ponderhit event. `stop_search`
    joins without a timeout.
- **An aborted search left the caller's position mid-tree.** A node or time limit
  unwinds by exception, skipping every unmake on the way back to the root. Selfplay
  searches the live game position, so a node-limited game raised `IndexError` or played
  on from the wrong position. The search now takes back everything left on the board
  before returning, through the same hooks as normal unmakes.
- **Hitting a node or time limit set the caller's stop event**, so a caller reusing one
  event got no search at all from every later call. Limits no longer touch the event.
- **`go infinite` sent `bestmove` before `stop`** when it finished early: a forced mate,
  no legal moves, or the depth cap. The protocol forbids this. The move is now held back
  until `stop`, as it already was for `go ponder` until `ponderhit` or `stop`.
- **`go nodes N` searched at least 2,048 nodes**, because the limit was only checked
  alongside the clock. It is now checked at every node.
- **`setoption name Hash` or `Clear Hash` during a search** swapped the transposition
  table out from under the worker, which could crash it into `bestmove 0000`. Both
  options now stop the running search first, as `position` and `ucinewgame` already did.
- **The evaluator hooks were never called.** The search made and unmade moves without
  calling `Evaluator.on_make` / `on_unmake`, so an incremental evaluator such as NNUE
  would have silently drifted out of sync. Every make and unmake in the search, including
  pseudo-legal moves taken back immediately and the unwinding after an abort, now goes
  through paired helpers. Null moves are deliberately not reported, since they move no
  pieces. `reset` is called at the start of every search.
- **`eval` could use stale evaluator state.** It now resynchronises the evaluator with
  the current position first, since `position` never touches it. During a search it
  replies `info string eval unavailable during search` instead of sharing the evaluator
  with the worker thread.

### Changed
- **The transposition table is packed into two `array('Q')` buffers**: the full key, and
  one word holding depth, score, bound, move, generation and a valid bit.
  - It used Python tuples before, which took several times the `Hash` setting, so a GUI
    asking for 1 GB could exhaust memory.
  - Memory now matches the setting at 16 bytes per entry, including the peak while
    clearing or resizing: old buffers are released first and new ones are built without
    a temporary copy.
  - `store` asserts every field fits its slot; these are the widths the C++ struct needs.
  - The replacement policy is unchanged. The generation counter now wraps at 256.
- `Searcher.search` accepts optional `stop_event` and `ponderhit_event` arguments, which
  it only reads. `Searcher.stopped` is now a property backed by the current stop event,
  so existing callers are unaffected.
- `UciEngine.stop_search` no longer takes a `timeout` argument.

### Verification
- The depth-4 benchmark is still exactly 28,499 nodes.
- Every new behaviour test fails against the previous code:
  - an immediate `stop`, `ponderhit` or second `go` (with the search start delayed to
    widen the window)
  - `go infinite` on a mate-in-one and on a stalemate holds `bestmove` until `stop`
  - Hash and Clear Hash mid-search return a legal move
  - a node- or time-aborted search returns the caller's position unchanged and leaves the
    caller's stop event clear, and a node-limited selfplay game plays only legal moves
  - small node limits are exact
  - a mirror evaluator, driven only by the hooks, stays in sync through null moves,
    quiescence, check evasions and an aborted search, and `eval` after `position`
    resynchronises it
  - TT rebuilds peak at the `Hash` setting, and out-of-range fields are rejected
- The key-0 and extreme-field TT tests also pass on the old tuple table. They guard the
  new packing rather than reproduce a bug. The test for a stop event set before the
  search starts fails on the old code only because the argument did not exist.
- Speed is unchanged within noise: seven interleaved benchmark runs gave a median of
  14,964 nodes per second against 14,992 before.

---

## [Phase 8] — Strength testing and tuning

Infrastructure for answering the only question that really matters about a change: did
it make the engine stronger? Everything before this measured whether the engine was
*correct*.

### Added
- `src/engine/stats.py` — Elo conversions, confidence intervals on a match result, and a
  generalised SPRT giving an accept / reject / keep-playing verdict.
- `src/engine/selfplay.py` — engine-versus-engine matches. Each randomised opening is
  played twice with colours reversed, so an unbalanced start helps both sides equally.
  Optionally records labelled positions for tuning.
- `src/engine/epd.py` — EPD parsing with `bm`, `am`, `dm` and `id` operations.
- `data/mates.epd` — 24 forced-mate positions, generated from random games and each
  verified by an independent brute-force solver, not written from memory.
- `tools/epdsuite.py` — runs a suite and reports the solve rate.
- `tools/bench.py` — benchmark with a recorded baseline (`data/bench.json`) and a
  `--check` mode that fails when the node count moves.
- `tools/selfplay.py` — match runner with live Elo and SPRT output, and a `--record` mode
  for building tuning datasets.
- `tools/tune.py` — Texel tuning: fits scalar evaluation weights by coordinate descent
  against game results, after finding the sigmoid scaling for the dataset.
- `tests/test_stats.py` and `tests/test_selfplay.py` — 54 tests.
- Makefile targets `bench-check`, `tactics` and `selfplay`.

### Changed
- `ClassicalEvaluator` accepts an optional `Weights` set, so candidate weights can be
  compared in one process without touching module state. Behaviour with the default set
  is identical, confirmed by an unchanged benchmark of 28,499 nodes.
- `Weights` groups every scalar term a tuner may fit. Piece-square and mobility tables
  stay fixed; they are derived, not fitted.
- `make bench` now runs `tools/bench.py`, and `make check` also runs `bench-check`.

### Fixed
- **`--sprt` did not end the match.** Once the test was decided, the runner stopped
  printing but kept playing every remaining pair, and the final verdict could differ from
  the one reached. The `on_pair` callback of `run_match` can now return `True` to stop.

### Verification
- A configuration playing itself scores exactly 50%. Any deviation would indicate a
  colour bug or state leaking between games.
- Depth 3 beats depth 1 over a match, which is the most basic strength sanity check.
- The mate suite is validated independently of the engine: every listed move is confirmed
  legal, and every mate-in-one is confirmed to be mate by playing it out.
- Elo and SPRT arithmetic checked against known values; SPRT bounds against the closed
  form for 5%/5% error rates.
- Tuned weight sets are checked to preserve the colour-symmetry invariant.
- 474 fast tests and 35 slow, ruff and `mypy --strict` clean.

### Notes
- **A lower tuning error is not a stronger engine.** Tuning on 1,642 positions from
  twenty depth-2 games reduced the error by 11.8%, but the tuned weights then scored
  13W-21L-6D at depth 3, about -70 Elo. The 95% interval (-181 to +28) still includes
  zero, so the match does not prove them weaker, but it gives no reason to adopt them.
  The default weights are unchanged.
- The mate suite is solved 24/24 at depth 4, so it works as a regression gate rather than
  as a discriminating benchmark.
- Self-play in Python is slow: 40 games at depth 3 take about six minutes, so a
  1,000-game SPRT is impractical here. For serious testing, use `cutechess-cli`.

---

## [Phase 7] — Full UCI

The search moves off the main thread, which is what makes the rest of the protocol
possible: until now `stop` could not work, because nothing was reading input while the
engine thought.

### Added
- Search runs on a daemon worker thread. The main thread stays in its read loop, so
  `isready`, `stop`, `ponderhit` and `quit` are processed while a search is running.
- `stop` ends the search and waits for it to report a move. Measured at roughly 0.1s to
  go from `stop` to `bestmove` on an infinite search.
- **Pondering.** `go ponder` searches on the opponent's clock and, per the protocol,
  withholds `bestmove` until released. `ponderhit` switches the running search onto the
  real time budget without restarting it, deliberately keeping the original start time so
  time already spent counts rather than being given away.
- `searchmoves` restricts the search to a given set of root moves.
- Options `Threads` (declared, accepts 1), `Ponder`, and the `Clear Hash` button, joining
  the existing `Hash` and `Move Overhead`.
- `UciEngine.wait_for_search()` and `stop_search()` so scripts and tests can drive an
  asynchronous search deterministically.
- `tests/test_uci_threading.py` — 29 tests.

### Changed
- Output goes through a lock, since the search thread emits `info` lines while the main
  thread may be writing replies.
- `go` hands the search a **copy** of the position, so a `position` command arriving
  mid-search cannot mutate the board being searched.
- `go` while a search is running stops the previous one first.
- `position`, `ucinewgame` and `quit` all stop any running search.
- `setoption` accepts valueless buttons as well as `name ... value ...`.
- An exception inside the search is reported as `info string` followed by
  `bestmove 0000`, rather than leaving the GUI waiting forever.

### Fixed
- **`searchmoves` had no effect.** The root was filtered in `_legal_root_moves`, but the
  search then regenerated its own moves at ply 0 and ignored the restriction. The root
  move list is now fixed up front and used directly by the search.
- `ponder` was parsed as `infinite`, which discarded the clock information that
  `ponderhit` needs.

### Verification
- Concurrency tested by timing: `isready` answered mid-search in under half a second
  while the search provably continues, `stop` returns a legal move promptly, and a
  `position` command during a search does not corrupt the move being searched.
- Two subprocess tests drive a real engine process over pipes: one interrupts an infinite
  search with `stop`, the other sends `quit` mid-search and asserts a clean exit.
- Benchmark unchanged at 28,499 nodes, confirming the root rework did not alter search
  behaviour.
- 421 fast tests and 34 slow, ruff and `mypy --strict` clean.

### Notes
- `Threads` is declared but fixed at 1; parallel search is a phase 10 concern, since
  Python's global interpreter lock makes it pointless here.

---

## [Phase 6] — Search enhancements

Four additions, deliberately scoped. Every one is a pure speed optimisation, so the
tests prove that the search still reaches the same conclusions.

### Added
- `src/engine/search/tt.py` — a direct-mapped transposition table with depth-preferred
  replacement, generation-based ageing, exact/lower/upper bounds, and mate scores
  converted to be node-relative on store and root-relative on probe.
- `src/engine/search/ordering.py` — static exchange evaluation with x-ray attackers,
  killer moves and a butterfly history table that halves itself when it saturates.
- **Null-move pruning** with a zugzwang guard; it is skipped in check, at principal
  variation nodes, at shallow depth, near mate scores, and in pawn-and-king-only endings.
- **Late move reductions** using a logarithmic depth/move-number table, with a reduced
  null-window search and a full-depth re-search when a move beats alpha.
- SEE-based pruning of losing captures in quiescence.
- `tests/test_search_enhancements.py` — 41 focused tests.

### Changed
- Move ordering is now: table move, promotions, winning captures, killers, history,
  losing captures.
- `setoption name Hash` resizes the table; `ucinewgame` clears the table and ordering
  heuristics without rebuilding the searcher.
- UCI `info` lines report `hashfull`.

### Verification
- **Depth-4 benchmark: 225,394 nodes → 28,499, about eight times fewer.** Best moves
  remained unchanged in the benchmark positions.
- Five seconds from the starting position reaches depth 7 instead of depth 5;
  Kiwipete reaches depth 5 instead of depth 3.
- Exchange evaluation tests cover free captures, defended pawns, equal trades,
  recapture chains, least-valuable-attacker ordering and x-ray attackers.
- Table tests cover round-trips, key collisions, mate-score conversion, replacement,
  move preservation, resizing and clearing.
- Equivalence tests cover tactics, mates, determinism and searcher reuse.
- The fast suite passes 391 tests; 34 slow tests are run separately. `mypy --strict` passes.

### Notes
- Still out of scope: futility and reverse-futility pruning, late-move pruning, history
  pruning, aspiration windows, check and singular extensions, counter-move heuristics,
  and fully legal move generation with pin detection.
- Exchange evaluation costs nodes per second, but the node reduction more than offsets
  that cost.

---

## [Phase 5] — Core search

The engine starts actually playing chess rather than reacting to the position in front
of it.

### Added
- `src/engine/search/searcher.py` — fail-soft negamax with alpha-beta pruning, iterative
  deepening, a triangular principal-variation table, and mate-distance pruning.
- **Quiescence search** — captures and promotions only, with stand-pat and delta pruning,
  and full evasion generation when in check. Without it the search stops mid-exchange and
  believes a half-finished trade.
- Draw detection inside the search: repetition, the fifty-move rule, and insufficient
  material. A single repetition counts as a draw, since waiting for a threefold would let
  the search believe it can repeat once for free.
- Mate scores adjusted by distance, so a faster mate is preferred, plus
  `is_mate_score` and `mate_distance_in_moves` for UCI reporting.
- Move ordering: previous iteration's PV first, then promotions, then captures by
  most-valuable-victim / least-valuable-attacker. Phase 6 replaces this.
- `src/engine/search/time_manager.py` — `SearchLimits` parsed from `go`, and a
  `TimeManager` producing a soft limit (checked between iterations) and a hard limit
  (aborts mid-search).
- `tests/test_search.py` — 58 tests.

### Changed
- `go` now runs a real search and streams one `info` line per iteration with depth,
  seldepth, score, nodes, nps, time and the full principal variation.
- `bestmove` includes a `ponder` move when the principal variation is long enough.
- `stop` sets the searcher's stop flag, which is honoured both mid-search and between
  iterations.
- `setoption name Move Overhead` now takes effect.
- `bench` searches fixed positions to a fixed depth instead of running perft, giving a
  deterministic node count that acts as a regression canary.

### Fixed
- **Illegal positions could crash the engine.** A FEN where the side *not* to move is in
  check is unreachable, but move generation would happily capture the king and then index
  off the end of a bitboard list. `Position.set_fen` now rejects positions with the wrong
  number of kings, or with the side not to move left in check.
- A checkmated or stalemated root returned a score of zero regardless; it now returns a
  proper mate or draw score.

### Verification
- Finds mate in one and back-rank mates, prefers the faster mate, and reports mate scores
  correctly through UCI.
- Quiescence proven to avoid a capture that loses a queen to a recapture, which a search
  without it would play.
- Alpha-beta proven to prune: depth 4 from the starting position costs roughly 3k nodes
  against the 197,281 that perft visits.
- Invariants across a corpus of positions: the search never mutates the position, always
  returns a legal move, and the principal variation is a playable sequence validated move
  by move against python-chess.
- Depth, node, movetime and stop-flag limits all tested.
- 341 fast tests, ruff and `mypy --strict` clean.

### Notes
- Baseline `bench 4`: 225,394 nodes at roughly 10k nodes per second. Useful depth in a
  few seconds is about 5 ply; phase 6 is what makes that number respectable.
- Recursion is bounded by `MAX_PLY = 128`, which also keeps Python's stack happy.

---

## [Phase 4] — Static evaluation

The first component with no objectively correct answer. Verified by invariants and
directional sanity rather than by matching a reference.

### Added
- `src/engine/eval/__init__.py` — the `Evaluator` protocol: `evaluate`, `reset`,
  `on_make`, `on_unmake`. The search will depend only on this, never on a concrete
  evaluator. **This is the NNUE seam.**
- `src/engine/eval/terms.py` — every tunable weight in one module as `(midgame, endgame)`
  pairs, so phase 8's Texel tuning has a single place to fit.
- `src/engine/eval/psqt.py` — piece-square tables generated from chess principles rather
  than written out as literals, keeping the reasoning visible in code.
- `src/engine/eval/classical.py` — `ClassicalEvaluator`, scoring material, piece-square
  tables, mobility (excluding squares covered by enemy pawns), pawn structure (isolated,
  doubled, backward, passed with rank scaling and a protected-passer bonus), king safety
  (pawn shield plus a king-zone attacker count), bishop pair, rook on open and semi-open
  files, rook on the seventh, knight and bishop outposts, a tempo bonus, and
  insufficient-material draw detection.
- Pawn structure results cached by the pawn-only Zobrist key, which barely changes
  during a search.
- `tests/test_eval.py` — 58 tests.

### Changed
- `go` and the `eval` command now use the full evaluation instead of a material count.
  `eval` output changed from `material <n> cp` to `score <n> cp`.
- `UciEngine` accepts an `evaluator` argument, so the search can be run against a
  different evaluation without touching the protocol layer.

### Removed
- The placeholder `material_balance()` from `uci.py`.

### Fixed
- **Evaluation was asymmetric by one centipawn** between a position and its mirror.
  Every term was symmetric; the cause was `//`, which floors toward negative infinity, so
  `floor(n/24)` and `-floor(-n/24)` differ whenever there is a remainder. The taper now
  truncates toward zero. This is exactly the class of bug the symmetry test exists to
  catch, and it would have been invisible in play.

### Verification
- Evaluation is exactly symmetric under colour reversal, checked both on a fixed corpus
  and across more than 500 positions from randomly played games.
- Directional tests per term: passed pawns beat blocked ones, advanced passers beat
  backward ones, isolated and doubled pawns are penalised, the bishop pair is a bonus,
  rooks prefer open files, knights prefer the centre, exposed kings are penalised.
- King shelter is confirmed to be midgame-only, vanishing in pawn endgames as intended.
- Caching proven not to affect results, and evaluation proven not to mutate the position.
- 282 fast tests, ruff and `mypy --strict` clean.

### Notes
- Scores are side-to-move relative, which the search will assume everywhere.
- Weights are hand-chosen from chess principles, not tuned. They are expected to be wrong
  in detail and right in direction; phase 8 fits them properly.
- A lone minor piece is correctly scored as a dead draw, which makes some obvious-looking
  test positions evaluate to zero.

---

## [Phase 3.5] — UCI stub

The engine becomes loadable in a chess GUI and playable by hand.

### Added
- `src/engine/uci.py` — UCI protocol loop supporting `uci`, `isready`, `ucinewgame`,
  `setoption`, `debug`, `position` (both `startpos` and `fen`, with `moves`), `go`,
  `stop` and `quit`.
- Placeholder search: `go` picks the move maximising material after one ply, with random
  tie-breaking so games vary.
- Debug commands `d` (board, legal moves, check status), `eval`, `perft <n>`,
  `bench <depth>`, and `go perft <n>`.
- `src/engine/__main__.py` — `python -m engine`, with `perft`, `bench` and `d`
  subcommands so routine debugging does not require typing into the protocol loop.
- Console script entry point: `chess-engine`.
- `tests/test_uci.py` — 29 tests.

### Fixed
- `perft` emitted a newline embedded inside a single write. Harmless in a terminal but
  wrong for a line-based protocol where each write must be exactly one line.
- `BrokenPipeError` traceback when the reader closed the pipe (`| head`, or a GUI exiting
  mid-output). Python's shutdown flush raises a second time, so the fix redirects stdout
  to devnull after catching it, per the recipe in the Python docs. `KeyboardInterrupt`
  now returns 130 instead of a traceback.

### Notes
- `UciEngine` accepts a `write` callback, letting tests drive the protocol in-process.
  Fast, and failures produce real stack traces rather than parsed output.
- `material_balance()` is explicitly a placeholder and is replaced in phase 4.
- Threading, `stop` interruption and full `info` output are deferred to phase 7.

### Verification
- 224 fast tests, ruff and `mypy --strict` clean.
- Two tests run over real subprocess pipes to catch buffering issues the in-process path
  cannot. One plays a 40-ply game through subprocesses, validating every `bestmove`
  against python-chess.

---

## [Phase 3] — Perft validation

The correctness gate for move generation. Nothing after this point is built on unproven
foundations.

### Added
- `src/engine/perft.py` — `perft()` with bulk counting at depth 1, and `divide()`
  returning node counts per root move.
- `tests/data/perft_standard.epd` — the six standard perft positions plus Position 4
  mirrored.
- `tests/data/perft_edge_cases.epd` — fourteen positions each isolating one rule engines
  commonly break: en passant giving check, en passant while pinned diagonally, en passant
  exposing a discovered check, castling that gives check, castling blocked by attacked
  transit squares, promotion resolving a check, underpromotion giving check, self
  stalemate.
- `tests/test_perft.py` — splits cases by node count rather than by position, so CI gets
  a fast tier and `pytest -m slow` runs everything.
- `tools/perft_divide.py` — divide, plus `--bisect` which compares against python-chess
  and walks down to the shallowest position whose move set is wrong.
- Makefile targets `perft` and `perft-bisect`.

### Verification
- **All six standard positions match published node counts.**
- Fast tier: 195 tests, ~1M nodes, 13s. Slow tier: 32 tests, ~41M nodes, 4m30s.
- The bisect tool was validated against a deliberately planted bug (movegen silently
  dropping castling); it correctly reported the missing `e1c1` and `e1g1`.

### Notes
- Intermediate perft depths initially written from memory turned out to be wrong, in
  some cases by a wide margin, while every canonical published depth was correct. All
  intermediate values are now computed rather than recalled. Never hand-write perft
  numbers.
- Deeper published values are deferred to the C++ port: startpos D6 = 119,060,324,
  Kiwipete D5 = 193,690,690, Position 3 D7 = 178,633,661. Python is too slow for these
  to be practical test cases.

---

## [Phase 2] — Move generation

### Added
- `src/engine/move.py` — moves encoded as a single 16-bit integer:
  `from(6) | to(6) << 6 | flags(4) << 12`. Flag bit 4 marks a capture and bit 8 marks a
  promotion, making `is_capture` and `is_promotion` single mask tests and the promoted
  piece type `KNIGHT + (flags & 3)`.
- `src/engine/attacks.py` — precomputed knight, king and pawn attack tables; sliding
  attacks by classical ray scan behind `rook_attacks(sq, occ)` and
  `bishop_attacks(sq, occ)`, the exact signatures magic bitboards will later replace.
- `src/engine/movegen.py` — set-wise pawn generation (pushes, double pushes, captures,
  en passant, promotions), piece and castling generation, pseudo-legal generation with a
  legality filter, a captures-only generator for quiescence, and checkmate/stalemate
  detection.
- `Position.attackers_to`, `is_attacked_by`, `checkers`, `in_check`.
- `Position.make_move` / `unmake_move` on an `UndoInfo` stack, plus `make_null_move` /
  `unmake_null_move` for null-move pruning in phase 6.
- `CASTLING_MASK` in `types.py`: `rights & MASK[origin] & MASK[target]` handles king
  moves, rook moves and rook captures in one step.

### Changed
- **En passant squares are now recorded only when the capture is actually legal**
  (`Position._en_passant_is_legal`), applied both after a double push and when parsing a
  FEN. Two positions differing only by an uncapturable en passant square are the same
  position; recording it unconditionally would split transposition table entries and
  caused FEN mismatches against python-chess.

### Fixed
- Double-push generation masked the target rank instead of the intermediate rank,
  allowing double pushes from the wrong rank. Caught before it ever ran.

### Verification
- Differential tests against python-chess over randomly played games, comparing the full
  legal move set, FEN and Zobrist key at every ply.
- `make`/`unmake` round-trip tests asserting byte-for-byte restoration.
- 150 tests passing at the close of the phase.

### Notes
- Castling is encoded as the king's own move (`e1g1`, `e1c1`), with rook movement implied
  by the flag. Standard chess only; Chess960 was considered and explicitly dropped.
- Generation is pseudo-legal plus filtering rather than fully legal with pin detection:
  slower, but far easier to get right, and perft is what matters first.
- Make/unmake uses an undo stack rather than copy-make, because NNUE's incremental
  accumulator updates will require it and the C++ port will do the same.

---

## [Phase 1] — Board representation

### Added
- `src/engine/types.py` — colours, piece types, pieces, squares, castling constants, FEN
  character tables, and square name conversion. LERF indexing (A1 = 0, H8 = 63).
- `src/engine/bitboard.py` — bit scanning (`lsb`, `msb`, `pop_lsb`, `popcount` via
  `int.bit_count()`), non-wrapping directional shifts, file/rank masks, and precomputed
  geometry: `RAY_BB`, `BETWEEN_BB`, `LINE_BB`, passed and isolated pawn masks, king
  zones. Plus `print_bb` for debugging.
- `src/engine/zobrist.py` — fixed-seed keys for piece-square, castling, en passant file
  and side to move. Castling is indexed by the full 4-bit mask so updates are one XOR.
- `src/engine/board.py` — `Position` holding bitboards plus a redundant `piece_on[64]`
  array, with FEN parsing and serialisation. All mutation funnels through `put_piece`,
  `remove_piece` and `move_piece`, which also maintain `key` and `pawn_key`
  incrementally.
- `tests/test_bitboard.py`, `tests/test_board.py`.

### Verification
- Geometry tables checked exhaustively across all 4,096 square pairs, so they are proven
  before perft rather than surfacing as movegen bugs later.
- FEN round-trip property tests; incremental Zobrist keys compared against full
  recomputation.
- 55 tests passing at the close of the phase.

### Notes
- Colours, piece types and squares are plain `int` aliases rather than enums: enum
  attribute lookups are slow in hot loops, and plain integers map directly onto the C++
  enums this becomes.
- Python has no native unsigned 64-bit integer, so every left shift is masked with
  `U64_MASK`. Unmasked shifts do not overflow — they silently keep growing.
- The FEN parser accepts 4, 5 or 6 fields, since EPD-style FENs omit the clocks.

---

## [Phase 0] — Project scaffolding

### Added
- `pyproject.toml` — hatchling build, src-layout package, dev extras, `slow` pytest
  marker deselected by default, ruff and `mypy --strict` configuration.
- `.github/workflows/ci.yml` — lint, type check and the fast test tier on every push.
- `Makefile` — `install`, `test`, `test-slow`, `perft`, `bench`, `lint`, `typecheck`,
  `check`.
- `.gitignore`.

### Notes
- The engine has zero runtime dependencies; everything under `src/engine/` uses only the
  standard library.
- `python-chess` is a test-only dependency used as a reference oracle and is never
  imported by engine code.

---

## Unreleased

### Added
- `README.md` — introduction, roadmap with per-phase status, project layout,
  prerequisites with rationale, testing strategy, design decisions, and a glossary of
  roughly seventy terms covering board representation, move generation, testing,
  evaluation, search and strength measurement.
- `CHANGELOG.md` (this file).
