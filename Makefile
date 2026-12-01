.PHONY: test test-slow perft perft-bisect bench lint typecheck sync hooks check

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
	uv run python -m engine bench

lint:
	uv run ruff check .
	uv run ruff format --check .

typecheck:
	uv run mypy

check: lint typecheck test
