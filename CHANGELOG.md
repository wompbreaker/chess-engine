# Changelog

All notable changes to this project, grouped by development phase.

Phases follow the roadmap in [README.md](README.md). Each entry records what was added,
why it was needed, and how it was verified.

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
