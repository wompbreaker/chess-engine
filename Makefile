.PHONY: test test-slow lint typecheck sync hooks check

sync:
	uv sync

hooks:
	uv run pre-commit install --install-hooks

test:
	uv run pytest

test-slow:
	uv run pytest -m slow

lint:
	uv run ruff check .
	uv run ruff format --check .

typecheck:
	uv run mypy

check: lint typecheck test
