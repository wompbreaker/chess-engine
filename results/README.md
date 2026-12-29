# Match results, v3.5 to v9

Seven matches of 1000 games, each release against the one before it. All use 5 s + 0.05 s per
move, 16 MB hash, three games at a time, and openings played twice with colours reversed.
No game in any run ended on time, by a crash or by an illegal move.

[progression.md](progression.md) and [progression.png](progression.png) are the figures to
cite. They combine the reruns of the first three matches with the originals of the next three and the
match of v9.

| Match | Run used | Build |
|---|---|---|
| v4 vs v3.5, v5 vs v4, v6 vs v5 | [2026-12-24](2026-12-24) | tag `cpp-v3.5-v8.1` (`bff14ed`), recorded in each `run.json` |
| v7 vs v6, v8 vs v7, v8.1 vs v8 | [2026-12-14](2026-12-14) | byte-identical to a clean build of `bff14ed` |
| v9 vs v8.1 | [2026-12-29](2026-12-29) | v9: byte-identical to a build of the release; v8.1: `bff14ed` |

## Why three matches were played again

The first three matches of 2026-12-14 were played by an earlier build that can no longer be
identified. In v5 vs v4 and v6 vs v5 the games show that it lacked one feature of the tagged
build: stopping after depth 1 when only one move is legal. For v4 vs v3.5 the games cannot
settle which build played.

The reruns agree with the originals within the error margins:

| Match | 2026-12-14 | 2026-12-24 |
|---|---:|---:|
| v4 vs v3.5 | +6 [-12, +24] | -1 [-19, +16] |
| v5 vs v4 | 1000 wins out of 1000 | 1000 wins out of 1000 |
| v6 vs v5 | +467 [+434, +507] | +480 [+446, +521] |

## Reading the numbers

- **v5 vs v4 is not a measurement of +800.** v5 won every game, so the match only shows that
  the gap is very large. The tools cap such a score at 800 Elo, and every later total
  includes that cap. The intervals of the totals do not account for it.
- **Four of the seven steps are too small to resolve.** The intervals of v4 vs v3.5, v7 vs v6,
  v8 vs v7 and v8.1 vs v8 all include zero.
- **v9 vs v8.1 is a lopsided match.** v9 scored 96%, so a few games more or less change the Elo
  a lot. The interval shows this.
- **v9 was built before its tag.** `run.json` names `a5c4131`, a commit of the release branch from
  before a rebase. The checksum of the binary identifies the build.
- **Other work ran during v9 vs v8.1.** Short tests of the tools ran on the same computer during
  about the first 400 games. Both engines played under the same conditions.
- **Eight games have no moves.** Games 907 to 914 of v8.1 vs v8 were lost from `games.pgn`.
  Their results were restored from `cutechess.log`.
- **The openings differ slightly between the dates.** On 2026-12-14 three comment lines at the
  top of the openings file were played as if they were openings. They were removed before the
  reruns.

## Files

Each run holds `games.pgn`, `cutechess.log`, `standings.txt` and `plots.png`. The reruns
and the match of v9 also have `run.json`, with commits, checksums, compiler, machine and the
exact command. The files are unaltered copies, except that `run.json` gives the openings and
output paths relative to the repository. `2026-12-14/progression.*` is the original table and chart.

To rebuild the engines: `uv run python tools/engines.py cpp-v3.5-v8.1`, and the same with `v9`.
