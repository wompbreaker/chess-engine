.PHONY: test test-slow perft perft-bisect bench bench-check tactics selfplay lint typecheck sync hooks check \
	cpp-build cpp-debug cpp-test cpp-bench cpp-tactics gen-tables gen-tables-check parity parity-full tournament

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

# --- C++ engines (one binary per Python tag, see cpp/) ---------------------------

CPP_BIN := cpp/build/release/bin

cpp-build:
	cd cpp && cmake --preset release && cmake --build --preset release -j

cpp-debug:
	cd cpp && cmake --preset debug && cmake --build --preset debug -j && ctest --preset debug -j 4

cpp-test: cpp-build
	cd cpp && ctest --preset release -j 4
	CHESS_ENGINE_CPP_DIR=$(CPP_BIN) uv run pytest tests/test_cpp_parity.py

cpp-bench: cpp-build
	@for v in v3.5 v4 v5 v6 v7 v8 v8.1; do echo "== $$v"; $(CPP_BIN)/chess-engine-$$v bench | tail -2; done

cpp-tactics: cpp-build
	uv run python tools/epdsuite.py data/mates.epd --depth 4 --engine $(CPP_BIN)/chess-engine-v8.1

gen-tables:
	uv run python tools/gen_cpp_tables.py

gen-tables-check:
	uv run python tools/gen_cpp_tables.py --check

parity: cpp-build
	uv run python tools/version_parity.py

parity-full: cpp-build
	uv run python tools/version_parity.py --full

tournament: cpp-build
	uv run python tools/tournament.py
