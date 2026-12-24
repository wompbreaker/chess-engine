.PHONY: build test debug tsan perft-deep bench tactics perft tournament format lint tools-test check hooks

ENGINE := build/release/bin/chess-engine

# --- The engine ---

build:
	cmake --preset release
	cmake --build --preset release --parallel

test: build
	ctest --preset release --parallel 4

# AddressSanitizer and UndefinedBehaviorSanitizer
debug:
	cmake --preset debug
	cmake --build --preset debug --parallel
	ctest --preset debug --parallel 4

# ThreadSanitizer
tsan:
	cmake --preset tsan
	cmake --build --preset tsan --parallel
	ctest --preset tsan --parallel 4

# Billions of nodes, a few minutes
perft-deep: build
	build/release/chess_core_tests --gtest_also_run_disabled_tests --gtest_filter=Perft.DISABLED_Deep

bench: build
	$(ENGINE) bench

# --- Python tooling (uv run) ---

tactics: build
	uv run python tools/epdsuite.py data/mates.epd --depth 4

# Compare with python-chess and find the first wrong position
perft: build
	uv run python tools/perft_divide.py --depth 4 --bisect

# The working tree against the last release: build that once with tools/engines.py
tournament: build
	uv run python tools/tournament.py --versions dev v8.1

format:
	uv run pre-commit run clang-format --all-files
	uv run ruff format .

lint:
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy

tools-test:
	uv run pytest

check: test lint tools-test

hooks:
	uv run pre-commit install --install-hooks
