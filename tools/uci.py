"""Drive a UCI engine over pipes."""

from __future__ import annotations

import queue
import subprocess
import threading
import time
from collections.abc import Callable

TIMEOUT = 600.0


class UciProcess:
    """A UCI engine on pipes, read by a background thread so reads can time out."""

    def __init__(self, command: list[str]) -> None:
        self.command = command
        self.process = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            bufsize=1,
        )
        self._lines: queue.Queue[str | None] = queue.Queue()
        self._reader = threading.Thread(target=self._read, daemon=True)
        self._reader.start()

    def _read(self) -> None:
        assert self.process.stdout is not None
        for line in self.process.stdout:
            self._lines.put(line.rstrip("\r\n"))
        self._lines.put(None)

    def send(self, line: str) -> None:
        assert self.process.stdin is not None
        self.process.stdin.write(line + "\n")
        self.process.stdin.flush()

    def read_until(self, done: Callable[[str], bool], timeout: float = TIMEOUT) -> list[str]:
        lines: list[str] = []
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(f"{self.command[0]}: no reply; got {lines[-5:]}")
            try:
                line = self._lines.get(timeout=remaining)
            except queue.Empty:
                continue
            if line is None:
                raise RuntimeError(f"{self.command[0]} exited; got {lines[-5:]}")
            lines.append(line)
            if done(line):
                return lines

    def ask(self, command: str, done: Callable[[str], bool]) -> list[str]:
        self.send(command)
        return self.read_until(done)

    def divide(self, fen: str, depth: int) -> dict[str, int]:
        """Perft node counts for every root move."""
        self.send(f"position fen {fen}")
        lines = self.ask(f"perft {depth}", lambda line: line.startswith("nodes "))
        pairs = (line.split(": ") for line in lines if ": " in line)
        return {uci: int(count) for uci, count in pairs}

    def close(self) -> None:
        try:
            self.send("quit")
            self.process.wait(timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            self.process.kill()
