"""Deciding how long to think.

The split between a soft and a hard limit matters: the soft limit is checked only
between iterations of iterative deepening, so a started iteration is usually allowed to
finish, while the hard limit aborts mid-search to avoid losing on time.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from ..types import WHITE, Color, Move

#: Depth beyond which iterative deepening stops regardless of time.
MAX_DEPTH = 64


@dataclass
class SearchLimits:
    """Parsed from the UCI ``go`` command."""

    depth: int | None = None
    nodes: int | None = None
    movetime: int | None = None
    wtime: int | None = None
    btime: int | None = None
    winc: int = 0
    binc: int = 0
    movestogo: int | None = None
    infinite: bool = False
    move_overhead: int = 10
    searchmoves: list[Move] = field(default_factory=list)

    @classmethod
    def parse(cls, tokens: list[str], move_overhead: int = 10) -> SearchLimits:
        limits = cls(move_overhead=move_overhead)
        index = 0
        while index < len(tokens):
            token = tokens[index]
            if token in {"infinite", "ponder"}:
                limits.infinite = True
            elif index + 1 < len(tokens):
                value = tokens[index + 1]
                if not value.lstrip("-").isdigit():
                    index += 1
                    continue
                number = int(value)
                if token == "depth":
                    limits.depth = number
                elif token == "nodes":
                    limits.nodes = number
                elif token == "movetime":
                    limits.movetime = number
                elif token == "wtime":
                    limits.wtime = number
                elif token == "btime":
                    limits.btime = number
                elif token == "winc":
                    limits.winc = number
                elif token == "binc":
                    limits.binc = number
                elif token == "movestogo":
                    limits.movestogo = number
                index += 1
            index += 1
        return limits


class TimeManager:
    """Turns :class:`SearchLimits` into soft and hard deadlines."""

    def __init__(self, limits: SearchLimits, side_to_move: Color) -> None:
        self.limits = limits
        self.start = time.perf_counter()
        self.soft_limit, self.hard_limit = self._budget(limits, side_to_move)
        self.max_depth = min(limits.depth or MAX_DEPTH, MAX_DEPTH)
        self.max_nodes = limits.nodes

    @staticmethod
    def _budget(limits: SearchLimits, side_to_move: Color) -> tuple[float, float]:
        if limits.infinite or (limits.depth is not None and limits.movetime is None):
            return float("inf"), float("inf")

        if limits.movetime is not None:
            budget = max(1, limits.movetime - limits.move_overhead) / 1000
            return budget, budget

        remaining = limits.wtime if side_to_move == WHITE else limits.btime
        if remaining is None:
            if limits.nodes is not None:
                return float("inf"), float("inf")
            return 1.0, 1.0  # no clock information at all: think briefly and move

        increment = limits.winc if side_to_move == WHITE else limits.binc
        moves_left = limits.movestogo or 30
        overhead = limits.move_overhead

        usable = max(1, remaining - overhead)
        target = usable / moves_left + increment * 0.75
        # Never commit more than a fifth of the clock to one move.
        target = min(target, usable * 0.2)
        hard = min(usable * 0.5, target * 4)
        return max(target, 1) / 1000, max(hard, 1) / 1000

    def elapsed(self) -> float:
        return time.perf_counter() - self.start

    def should_start_iteration(self, depth: int) -> bool:
        if depth > self.max_depth:
            return False
        # An iteration typically costs several times the previous one, so starting a new
        # one past roughly half the budget usually means aborting it part-way.
        return self.elapsed() < self.soft_limit * 0.5

    def should_stop(self) -> bool:
        return self.elapsed() >= self.hard_limit
