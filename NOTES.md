# Notes

Working notes: what is going on, and why things are the way they are. Results with numbers are in
[CHANGELOG.md](https://github.com/wompbreaker/chess-engine/blob/main/CHANGELOG.md). Last updated
2026-12-29, 16:40 UTC.

This file is alone on the branch `notes`, which takes direct pushes. It is checked out in its own
worktree, and `NOTES.md` in the other worktrees is a link to it (ignored in `.git/info/exclude`).

## Goal

- Make v9 clearly stronger and faster than v8.1. Search first (#54), then evaluation (#56).
- Finish the project by about 2027-01-05: the hand-written evaluation, then NNUE (#57 to #60), then
  vision (#61 to #65).
- The matches from v3.5 to v8.1 are data for a master's thesis.

## Status

**Done, on main:** reverse futility and futility pruning, history penalties, late move pruning, hash
table in quiescence, continuation history.

**In progress.** Each branch is built on the one above it, so merge them in this order:

| Branch | State |
|---|---|
| `feat/history-reductions` (`b27989c`) | SPRT accepted, +10.3 [+6, +15] (run 52400884502, tested as `ba7868c`). PR open, waiting for the merge |
| `feat/aspiration-windows` (`148b6e8`) | SPRT accepted, +32.2 [+28, +37], 5639 wins, 5108 draws, 4253 losses (run 52409653335, saved in `tournaments/`). To do after the merge above: rebase, changelog, PR |
| `feat/check-extensions` (`93dd8ae`) | Trial about level, -3.8 [-21, +14] (run 52409680630). To do: start the full SPRT against `148b6e8` |

- A result counts only if the branches above it are accepted. If one is rejected, take it out and
  test the ones after it again.
- After an accepted SPRT: save the run in a new folder in `tournaments/`, put the result in the
  changelog, then open the PR.
- After each merge, rebase the next branch: `git rebase --onto origin/main <old parent commit>`. Old
  parents: `ba7868c` for aspiration windows, `148b6e8` for check extensions. Conflicts so far were
  only in the changelog, README and pinned counts.
- Do not rebase or force-push `feat/check-extensions` before its SPRT has built its engines. The
  workflow finds both commits through that branch.

**Next in search:** stronger late move reductions, less depth for nodes without a hash move, searching
the hash move before generating the others, more time when the best move keeps changing.

**Then:** the NNUE design doc (#57) before the data generator, so that it saves position, score and
result; one tuning pass of the evaluation; v9 against v8.1 over 1,000 games at 5+0.05; release.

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
- **`python/` is frozen**, kept but not improved. `tools/` stays in Python. CI has no Python jobs.

## Areas touched

- `src/search/searcher.*`: all the pruning, reductions, extensions and aspiration windows.
- `src/search/ordering.*`: history penalties, continuation history.
- `src/search/tt.hpp`: `prefetch`, which has a separate code path for MSVC.
- `tests/test_search.cpp`, `tests/test_uci.cpp`, `README.md`: pinned node counts.
- `.github/workflows/sprt.yml`, `tools/tournament.py combine`: SPRTs on GitHub.

## Open questions and known issues

- How much more work does the hand-written evaluation (#56) need, now that NNUE will replace it?
  Suggested: none, so that the week goes to NNUE and vision.
- The `clang (ubuntu-latest)` job runs on PRs but is not a required check on main.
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
  (unverified). The new tuner needs far more data and a held-out set.
