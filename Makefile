.PHONY: test test-slow perft perft-bisect bench bench-check tactics selfplay lint typecheck sync hooks check

sync:
	uv sync

hooks:
	uv run pre-commit install --install-hooks

test:
	uv run pytest

test-slow:
	uv run pytest -m slow

perft:
	uv run python tools/perft_divide.py --depth 5

perft-bisect:
	uv run python tools/perft_divide.py --depth 5 --bisect

bench:
	uv run python tools/bench.py

bench-check:
	uv run python tools/bench.py --check

tactics:
	uv run python tools/epdsuite.py data/mates.epd --depth 4

selfplay:
	uv run python tools/selfplay.py --pairs 20 --depth 3 --sprt

lint:
	uv run ruff check .
	uv run ruff format --check .

typecheck:
	uv run mypy

check: lint typecheck test bench-check
