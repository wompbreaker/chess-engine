# Notes

Working notes: what is going on, and why things are the way they are. Results with numbers are in
[CHANGELOG.md](https://github.com/wompbreaker/chess-engine/blob/main/CHANGELOG.md). Last updated
2026-12-29, 17:51 UTC.

This file is alone on the branch `notes`, which takes direct pushes. It is checked out in its own
worktree, `chess-engine-notes`, and `NOTES.md` in the main folder is a link to it (ignored in
`.git/info/exclude`). All other work happens in the main folder.

## Goal

- Make v9 clearly stronger and faster than v8.1, through the search (#54).
- Finish the project by about 2027-01-05: NNUE (#57 to #60), with vision (#61, #62, #64 and
  #65) alongside.
- The matches from v3.5 to v8.1 are data for a master's thesis.

## Status

**Done, on main:** reverse futility and futility pruning, history penalties, late move pruning, hash
table in quiescence, continuation history, history-guided reductions, aspiration windows (#106), the
NNUE design (#107), the data generator (#108).

**In progress:**

| Branch | State |
|---|---|
| `feat/check-extensions` (`93dd8ae`) | Trial about level, -3.8 [-21, +14]. Full SPRT against `148b6e8` running: run 52566927857 |

- After an accepted SPRT: save the run in a new folder in `tournaments/`, put the result in the
  changelog, then open the PR.
- After each merge, rebase the next branch: `git rebase --onto origin/main <old parent commit>`. The
  old parent of `feat/check-extensions` is `148b6e8`. Conflicts so far were only in the changelog,
  README and pinned counts.
- Do not rebase or force-push `feat/check-extensions` before its SPRT has built its engines. The
  workflow finds both commits through that branch.

**NNUE:**

| Branch | State |
|---|---|
| `feat/nnue-evaluator` (`7157f75`) | `NnueEvaluator`, `EvalFile` and `tools/nnue.py` (#60). PR #109 open |
| `feat/nnue-training` | `training/`: training program and Colab notebook (#59). On top of `feat/nnue-evaluator`, not pushed |

- The full data set is being made: run 52577292080, 360,000 games with seed 2, from `e031dfa`. In the
  test run (seed 1) a runner needed 9 to 16 seconds for 200 games, so this should take up to about 50
  minutes and give about 29 million positions. Download the artifact `training-data` before GitHub
  deletes it, and keep its `run.json` with the network.
- Then train the first network (#59) with `training/train.ipynb` on Colab. Its `REF` must name a pushed
  branch until the training program is on main. Everything but the learning itself was tested on the PC;
  the CUDA build has not run on Colab yet.
- #60 stays open until it is compiled in and has passed its SPRT.

**Release of v9,** once the search branches are merged: version in `CMakeLists.txt`, `RELEASES` in
`tools/engines.py`, changelog, README, 1,000 games against v8.1 at 5+0.05, tag.

**Left for later:** stronger late move reductions, less depth for nodes without a hash move, searching
the hash move before generating the others, more time when the best move keeps changing.

## Decisions

- **One search change per SPRT**, bounds [0, 10] at 2+0.02, against the last accepted version. Only
  what passes is kept.
- **A 1,000-game trial only catches clear losses.** It is accurate to about 18 Elo: late move pruning
  had +4.2 in its trial and +21.8 in the full run.
- **SPRTs run on GitHub** (`sprt.yml`), because the PC has only 4 threads. Agree on the time before
  running a match on the PC.
- **`sprt.yml` always plays all its games** and applies the SPRT once at the end.
- **Pinned node counts** change only on purpose, in the same commit as the search change.
- **Late move pruning skips depth 1** and allows twice as many moves when the evaluation is improving.
  Without both, it lost 78.8 Elo.
- **Quiescence checks stand pat before the hash table.** Looking in the table first saved as many nodes
  but no time.
- **Checks are extended only at the horizon.** Extending all of them cost 42% more nodes and chose no
  better moves in the same time.
- **Continuation history makes the search about 5% slower** and is still worth it (+12.6 Elo).
- **Check extensions get a full SPRT** although the trial was level, because a trial cannot rule out a
  small gain. Without an accepted SPRT they are dropped.
- **No more work on the hand-written evaluation** (#56 closed), because NNUE replaces it. It stays as
  the fallback and as the opponent NNUE has to beat.
- **The first network** is small (128) and learns only from this engine's own games, so that it is
  entirely this project's work. Public data from stronger engines is an option for a later one.
- **Data comes from GitHub runners and training runs on Google Colab** with bullet. The PC cannot stay
  on for it, and AMD does not support its RX 6600 for the tools bullet needs.
- **bullet is pinned to `ba82af5`** (2026-12-23). Newer commits rewrote the operations our network uses
  on the day of the choice.
- **Our own program measures the held-out error and shuffles the data.** bullet has no validation, and
  bullet-utils shuffles differently every time and skips bad lines.
- **The first target is half score, half result,** a guess between the extremes. Errors of networks with
  different shares cannot be compared, only their games.
- **Self-play games end early** at 2,000 centipawns for four plies in a row. In 700 games, every
  position with 1,500 or more was won by the side ahead.
- **A self-play game depends only on seed, number and node limit,** so runners share one seed with
  separate ranges of games. A new data set needs a new seed.
- **The hand-written evaluation stays the default** until a trained network passes its SPRT. Compiling a
  network into the binary comes with that network, because there is no file to compile in before.
- **Only the NNUE output layer uses AVX2 intrinsics.** The accumulator updates are plain loops that the
  compilers vectorise. There is no NEON version; other CPUs use the plain one.
- **`EvalFile` makes a new `Searcher`,** because the hash table holds scores of the old evaluation.
- **Vision does not recognise pieces** (#63). It finds the squares that changed and compares them with
  the legal moves.
- **All six CI jobs are required on main,** including clang.
- **`python/` is frozen**, kept but not improved. `tools/` stays in Python. CI has no Python jobs.

## Areas touched

- `src/search/searcher.*`: all the pruning, reductions, extensions and aspiration windows.
- `src/search/ordering.*`: history penalties, continuation history.
- `src/search/tt.hpp`: `prefetch`, which has a separate code path for MSVC.
- `tests/test_search.cpp`, `tests/test_uci.cpp`, `README.md`: pinned node counts.
- `.github/workflows/sprt.yml`, `tools/tournament.py combine`: SPRTs on GitHub.
- `src/eval/nnue*`, `src/uci/engine.*`, `tools/nnue.py`: the neural network evaluation.
- `training/`: training program (Rust) and Colab notebook.
- `src/datagen/`, `tools/datagen.py`, `.github/workflows/datagen.yml`: training data.

## Open questions and known issues

- CI does not run clang-tidy. Only the pre-commit hook does, and it needs `cmake --preset release`.
- Dependabot alert 31 (moderate, `pillow` in `uv.lock`) is open. No fixed version exists. The flaw
  is in ImageMath, which neither `tools/` nor matplotlib uses.
- Only about 1% of reduced moves are searched again, so reductions are probably too careful.
- Futility and late move pruning make a move just to see whether it gives check. A cheaper test could
  save time (unverified: about 25% of the speed).
- `backup/95-before-rebase` and `backup/quiescence-before-restack` are local copies from before
  rebases. Compared with the merged commits: they hold only older versions of the same work.
- Issue #92 (formatting) is still open, although #93 and #94 are merged.

## Ruled out

Do not try these again without a new reason.

- **Late move pruning with (3 + depth²) / 2 moves from depth 1:** -78.8 Elo. Kept on
  `feat/late-move-pruning`.
- **Extending every check, or every check that loses no material:** see Decisions.
- **Quiescence: sharpening the stand-pat score with stored bounds, or caching the evaluation in the
  table.** The first saved nothing. The second was not built: evaluation takes only about 10% of the
  time.
- **Choosing between close settings by comparing moves with a deeper search.** The noise is about 15 in
  1,000 positions, and it favours the version that made the reference by about 40.
- **Speed (from earlier work, unverified):** a smaller undo record, profile-guided builds (about 1%),
  PEXT.
- **Tuning on few positions:** `python/tools/tune.py` overfitted 1,200 positions and lost about 163 Elo
  (unverified). Any new training needs far more data and a held-out
  set.
