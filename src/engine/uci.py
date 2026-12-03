"""UCI protocol loop.

This is deliberately a stub: ``go`` picks the move that maximises material after one
ply, so the engine is weak but legal and immediately loadable in a GUI. Phases 5-7
replace :meth:`UciEngine.search` with a real search and move the work onto a worker
thread so ``stop`` can interrupt it.

Commands beyond the protocol (``d``, ``eval``, ``perft``, ``bench``) exist for
debugging from a terminal and are what most of the manual testing goes through.
"""

from __future__ import annotations

import errno
import sys
import time
from collections.abc import Callable, Iterable

from . import __version__
from .board import Position
from .eval import ClassicalEvaluator, Evaluator
from .move import MOVE_NONE, move_to_uci
from .movegen import generate_legal, move_from_uci
from .perft import divide
from .search import (
    Searcher,
    SearchLimits,
    SearchResult,
    is_mate_score,
    mate_distance_in_moves,
)
from .types import STARTING_FEN

ENGINE_NAME = f"chess-engine {__version__}"
ENGINE_AUTHOR = "chess-engine"

BENCH_POSITIONS = (
    STARTING_FEN,
    "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1",
    "8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1",
    "r4rk1/1pp1qppp/p1np1n2/2b1p1B1/2B1P1b1/P1NP1N2/1PP1QPPP/R4RK1 w - - 0 10",
)


class UciEngine:
    def __init__(
        self,
        write: Callable[[str], None] | None = None,
        evaluator: Evaluator | None = None,
    ) -> None:
        self.pos = Position()
        self.debug = False
        self.move_overhead = 10
        self.hash_mb = 16
        self.evaluator: Evaluator = evaluator if evaluator is not None else ClassicalEvaluator()
        self.searcher = Searcher(self.evaluator, hash_mb=self.hash_mb)
        self._write = write if write is not None else _print_line

    # --- Protocol ---------------------------------------------------------

    def handle(self, line: str) -> bool:
        """Process one input line. Returns False when the engine should exit."""
        tokens = line.split()
        if not tokens:
            return True
        command, args = tokens[0], tokens[1:]

        if command in ("quit", "exit"):
            return False

        handlers: dict[str, Callable[[], None]] = {
            "uci": self.cmd_uci,
            "isready": self.cmd_isready,
            "ucinewgame": self.cmd_ucinewgame,
            "setoption": lambda: self.cmd_setoption(args),
            "debug": lambda: self.cmd_debug(args),
            "position": lambda: self.cmd_position(args),
            "go": lambda: self.cmd_go(args),
            "stop": self.cmd_stop,
            "d": self.cmd_display,
            "eval": self.cmd_eval,
            "perft": lambda: self.cmd_perft(args),
            "bench": lambda: self.cmd_bench(args),
        }
        handler = handlers.get(command)
        if handler is None:
            self._write(f"info string unknown command: {line.strip()}")
        else:
            handler()
        return True

    def cmd_uci(self) -> None:
        self._write(f"id name {ENGINE_NAME}")
        self._write(f"id author {ENGINE_AUTHOR}")
        self._write("option name Hash type spin default 16 min 1 max 1024")
        self._write("option name Move Overhead type spin default 10 min 0 max 5000")
        self._write("uciok")

    def cmd_isready(self) -> None:
        self._write("readyok")

    def cmd_ucinewgame(self) -> None:
        self.pos = Position()
        self.evaluator.reset(self.pos)
        self.searcher.tt.clear()
        self.searcher.ordering.clear()

    def cmd_setoption(self, args: list[str]) -> None:
        if "name" not in args or "value" not in args:
            return
        name = " ".join(args[args.index("name") + 1 : args.index("value")]).lower()
        value = " ".join(args[args.index("value") + 1 :])
        if name == "move overhead" and value.isdigit():
            self.move_overhead = int(value)
        elif name == "hash" and value.isdigit():
            self.hash_mb = max(1, min(1024, int(value)))
            self.searcher.tt.resize(self.hash_mb)

    def cmd_debug(self, args: list[str]) -> None:
        if not args:
            return
        self.debug = args[:1] == ["on"]

    def cmd_position(self, args: list[str]) -> None:
        if not args:
            return
        if args[0] == "startpos":
            fen, rest = STARTING_FEN, args[1:]
        elif args[0] == "fen":
            fen_tokens = []
            rest = []
            for index, token in enumerate(args[1:], start=1):
                if token == "moves":
                    rest = args[index:]
                    break
                fen_tokens.append(token)
            fen = " ".join(fen_tokens)
        else:
            self._write(f"info string malformed position command: {' '.join(args)}")
            return

        try:
            self.pos = Position(fen)
        except ValueError as error:
            self._write(f"info string {error}")
            return

        if rest and rest[0] == "moves":
            for uci in rest[1:]:
                try:
                    self.pos.make_move(move_from_uci(self.pos, uci))
                except ValueError as error:
                    self._write(f"info string {error}")
                    return

    def cmd_go(self, args: list[str]) -> None:
        if "perft" in args:
            index = args.index("perft")
            self.cmd_perft(args[index + 1 :])
            return

        limits = SearchLimits.parse(args, move_overhead=self.move_overhead)
        result = self.searcher.search(self.pos, limits, on_iteration=self._report)
        if result.best_move == MOVE_NONE:
            self._write("bestmove 0000")
            return
        ponder = result.pv[1] if len(result.pv) > 1 else None
        if ponder is not None:
            self._write(f"bestmove {move_to_uci(result.best_move)} ponder {move_to_uci(ponder)}")
        else:
            self._write(f"bestmove {move_to_uci(result.best_move)}")

    def cmd_stop(self) -> None:
        self.searcher.stopped = True

    def cmd_eval(self) -> None:
        score = self.evaluator.evaluate(self.pos)
        self._write(f"score {score} cp (side to move)")

    def _report(self, result: SearchResult) -> None:
        if is_mate_score(result.score):
            score = f"mate {mate_distance_in_moves(result.score)}"
        else:
            score = f"cp {result.score}"
        elapsed = max(result.time, 1e-9)
        pv = " ".join(move_to_uci(move) for move in result.pv)
        self._write(
            f"info depth {result.depth} seldepth {result.seldepth} score {score} "
            f"nodes {result.nodes} nps {int(result.nodes / elapsed)} "
            f"hashfull {self.searcher.tt.hashfull()} "
            f"time {int(elapsed * 1000)} pv {pv}"
        )

    # --- Debug commands ---------------------------------------------------

    def cmd_display(self) -> None:
        for line in str(self.pos).splitlines():
            self._write(line)
        legal = generate_legal(self.pos)
        self._write(f"legal moves ({len(legal)}): {' '.join(sorted(map(move_to_uci, legal)))}")
        self._write(f"in check: {self.pos.in_check()}")

    def cmd_perft(self, args: list[str]) -> None:
        depth = int(args[0]) if args and args[0].isdigit() else 1
        start = time.perf_counter()
        counts = divide(self.pos, depth)
        elapsed = max(time.perf_counter() - start, 1e-9)
        for uci in sorted(counts):
            self._write(f"{uci}: {counts[uci]}")
        total = sum(counts.values())
        self._write("")
        self._write(f"nodes {total} time {elapsed:.3f}s nps {int(total / elapsed)}")

    def cmd_bench(self, args: list[str]) -> None:
        """Search fixed positions to a fixed depth.

        The node count is deterministic, so any unexpected change to it means search
        behaviour changed. That makes it the cheapest regression check available.
        """
        depth = int(args[0]) if args and args[0].isdigit() else 4
        limits = SearchLimits(depth=depth)
        total = 0
        start = time.perf_counter()
        for fen in BENCH_POSITIONS:
            searcher = Searcher(ClassicalEvaluator(), hash_mb=self.hash_mb)
            result = searcher.search(Position(fen), limits)
            total += result.nodes
            self._write(f"{move_to_uci(result.best_move)}  {result.nodes:>9d}  {fen}")
        elapsed = max(time.perf_counter() - start, 1e-9)
        self._write(f"bench depth {depth} nodes {total} time {elapsed:.3f}s")
        self._write(f"nps {int(total / elapsed)}")


def _stdout_operation(operation: Callable[[], None]) -> None:
    try:
        operation()
    except OSError as error:
        # Windows can report a closed pipe as EINVAL instead of EPIPE.
        if sys.platform == "win32" and error.errno == errno.EINVAL:
            raise BrokenPipeError from error
        raise


def _print_line(text: str) -> None:
    # GUIs read line by line, so unflushed output looks like a hung engine.
    _stdout_operation(lambda: print(text, flush=True))


def loop(stream: Iterable[str] | None = None) -> None:
    source = sys.stdin if stream is None else stream
    engine = UciEngine()
    for line in source:
        if not engine.handle(line):
            break
