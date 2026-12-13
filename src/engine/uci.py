"""UCI protocol loop.

The search runs on a worker thread. That is what makes ``stop`` work at all: the main
thread stays in its read loop, so a command arriving mid-search is processed immediately
rather than after the search finishes.

Two consequences shape the code here. Output goes through a lock, since the search
thread writes ``info`` lines while the main thread may write replies. And ``go`` hands
the search a *copy* of the position, so a ``position`` command arriving during a search
cannot mutate the board being searched.

Commands beyond the protocol (``d``, ``eval``, ``perft``, ``bench``) exist for debugging
from a terminal and are what most manual testing goes through.
"""

from __future__ import annotations

import errno
import sys
import threading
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
        self.ponder_enabled = False
        self.evaluator: Evaluator = evaluator if evaluator is not None else ClassicalEvaluator()
        self.searcher = Searcher(self.evaluator, hash_mb=self.hash_mb)
        self._write_raw = write if write is not None else _print_line
        self._write_lock = threading.Lock()
        self._thread: threading.Thread | None = None
        # Created on the main thread before each worker starts, so a `stop` or
        # `ponderhit` that arrives before the search begins is still seen by it.
        self._stop_event = threading.Event()
        self._ponderhit_event = threading.Event()
        # Holds back `bestmove` for `go ponder` and `go infinite` until it is allowed:
        # set by `stop`, and by `ponderhit`.
        self._release_bestmove = threading.Event()

    # --- Internal helpers -----------------------------------------------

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

    def _write(self, text: str) -> None:
        # The search thread and the main thread both emit lines; interleaving them
        # mid-line would corrupt the protocol.
        with self._write_lock:
            self._write_raw(text)

    def _resolve_searchmoves(self, uci_moves: list[str]) -> list[int]:
        legal = {move_to_uci(move): move for move in generate_legal(self.pos)}
        resolved = []
        for uci in uci_moves:
            if uci in legal:
                resolved.append(legal[uci])
            else:
                self._write(f"info string ignoring unknown searchmove {uci}")
        return resolved

    def _run_search(
        self,
        pos: Position,
        limits: SearchLimits,
        stop: threading.Event,
        ponderhit: threading.Event,
    ) -> None:
        try:
            result = self.searcher.search(
                pos, limits, on_iteration=self._report, stop_event=stop, ponderhit_event=ponderhit
            )
            if limits.ponder or limits.infinite:
                # The protocol forbids `bestmove` while pondering or during an infinite
                # search, even one that has finished early (a forced mate, no legal
                # moves, the depth cap). Hold it until `ponderhit` or `stop`.
                self._release_bestmove.wait()
            self._emit_bestmove(result)
        except Exception as error:  # a crash here must not silently hang the GUI
            self._write(f"info string search failed: {error!r}")
            self._write("bestmove 0000")

    def _emit_bestmove(self, result: SearchResult) -> None:
        if result.best_move == MOVE_NONE:
            self._write("bestmove 0000")
            return
        best = move_to_uci(result.best_move)
        if len(result.pv) > 1:
            self._write(f"bestmove {best} ponder {move_to_uci(result.pv[1])}")
        else:
            self._write(f"bestmove {best}")

    def stop_search(self) -> None:
        """Ask the search to stop and wait for it to report a move.

        The join has no timeout on purpose: abandoning a live worker would leave two
        searches sharing one Searcher. The search checks for a stop every 2048 nodes.
        """
        if self._thread is None:
            return
        self._stop_event.set()
        self._release_bestmove.set()
        self._thread.join()
        self._thread = None

    def wait_for_search(self, timeout: float = 60.0) -> None:
        """Block until the current search reports a move. For scripts and tests."""
        if self._thread is not None:
            self._thread.join(timeout)

    @property
    def searching(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    # --- Protocol ---------------------------------------------------------

    def handle(self, line: str) -> bool:
        """Process one input line. Returns False when the engine should exit."""
        tokens = line.split()
        if not tokens:
            return True
        command, args = tokens[0], tokens[1:]

        if command in ("quit", "exit"):
            self.stop_search()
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
            "ponderhit": self.cmd_ponderhit,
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
        self._write("option name Threads type spin default 1 min 1 max 1")
        self._write("option name Move Overhead type spin default 10 min 0 max 5000")
        self._write("option name Ponder type check default false")
        self._write("option name Clear Hash type button")
        self._write("uciok")

    def cmd_isready(self) -> None:
        # Must answer even mid-search, which is exactly why the search is elsewhere.
        self._write("readyok")

    def cmd_ucinewgame(self) -> None:
        self.stop_search()
        self.pos = Position()
        self.evaluator.reset(self.pos)
        self.searcher.tt.clear()
        self.searcher.ordering.clear()

    def cmd_setoption(self, args: list[str]) -> None:
        if "name" not in args:
            return
        if "value" in args:
            name = " ".join(args[args.index("name") + 1 : args.index("value")]).lower()
            value = " ".join(args[args.index("value") + 1 :])
        else:
            name = " ".join(args[args.index("name") + 1 :]).lower()
            value = ""

        if name == "move overhead" and value.isdigit():
            self.move_overhead = int(value)
        elif name == "hash" and value.isdigit():
            # Resizing swaps the table out from under a running search.
            self.stop_search()
            self.hash_mb = max(1, min(1024, int(value)))
            self.searcher.tt.resize(self.hash_mb)
        elif name == "ponder":
            self.ponder_enabled = value.lower() == "true"
        elif name == "clear hash":
            self.stop_search()
            self.searcher.tt.clear()
            self.searcher.ordering.clear()
        elif name == "threads" and value not in ("", "1"):
            self._write("info string only one search thread is supported")

    def cmd_debug(self, args: list[str]) -> None:
        if not args:
            return
        self.debug = args[:1] == ["on"]

    def cmd_position(self, args: list[str]) -> None:
        self.stop_search()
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

        self.stop_search()
        limits = SearchLimits.parse(args, move_overhead=self.move_overhead)
        if limits.searchmoves_uci:
            limits.searchmoves = self._resolve_searchmoves(limits.searchmoves_uci)

        self._release_bestmove.clear()
        self._stop_event = threading.Event()
        self._ponderhit_event = threading.Event()
        # The search gets its own copy, so a `position` command arriving mid-search
        # cannot change the board underneath it.
        snapshot = self.pos.copy()
        self._thread = threading.Thread(
            target=self._run_search,
            args=(snapshot, limits, self._stop_event, self._ponderhit_event),
            daemon=True,
        )
        self._thread.start()

    def cmd_stop(self) -> None:
        self.stop_search()

    def cmd_ponderhit(self) -> None:
        """The opponent played the move being pondered on; switch to the real clock."""
        self._ponderhit_event.set()
        self._release_bestmove.set()

    def cmd_display(self) -> None:
        for line in str(self.pos).splitlines():
            self._write(line)
        legal = generate_legal(self.pos)
        self._write(f"legal moves ({len(legal)}): {' '.join(sorted(map(move_to_uci, legal)))}")
        self._write(f"in check: {self.pos.in_check()}")

    def cmd_eval(self) -> None:
        if self.searching:
            # The worker drives the evaluator's incremental state; evaluating here
            # would race with it.
            self._write("info string eval unavailable during search")
            return
        # `position` never touches the evaluator, so resynchronise before scoring.
        self.evaluator.reset(self.pos)
        score = self.evaluator.evaluate(self.pos)
        self._write(f"score {score} cp (side to move)")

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
    try:
        for line in source:
            if not engine.handle(line):
                break
    finally:
        engine.stop_search()
