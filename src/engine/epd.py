"""EPD (Extended Position Description) parsing.

EPD is a FEN followed by semicolon-separated operations. Only the handful used by test
suites is supported::

    <fen> bm e2e4 d2d4; dm 2; id "name";

``bm`` is the set of best moves, ``am`` moves to avoid, ``dm`` distance to mate.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class EpdRecord:
    """One position from a test suite."""

    fen: str
    best_moves: list[str] = field(default_factory=list)
    avoid_moves: list[str] = field(default_factory=list)
    mate_in: int | None = None
    identifier: str | None = None

    def is_solved_by(self, uci: str) -> bool:
        """True if playing ``uci`` satisfies the ``bm`` / ``am`` operations."""
        if self.avoid_moves and uci in self.avoid_moves:
            return False
        if self.best_moves:
            return uci in self.best_moves
        return bool(self.avoid_moves)

    @property
    def name(self) -> str:
        """The ``id`` operation, falling back to the FEN."""
        return self.identifier or self.fen


def parse_epd(line: str) -> EpdRecord | None:
    """Parse one EPD line, or return None for blanks and comments."""
    line = line.split("#", maxsplit=1)[0].strip()
    if not line:
        return None

    fields = line.split(";")
    head = fields[0].split()
    # The position may be given as 4-field EPD or full 6-field FEN.
    board_fields = head[:4]
    operations = head[4:]
    if len(board_fields) < 4:
        raise ValueError(f"EPD needs at least 4 board fields: {line!r}")

    # Numeric trailers belong to the FEN, not to an operation.
    while operations and operations[0].isdigit() and len(board_fields) < 6:
        board_fields.append(operations.pop(0))

    record = EpdRecord(fen=" ".join(board_fields))
    chunks = [" ".join(operations)] if operations else []
    chunks += [field.strip() for field in fields[1:]]

    for chunk in chunks:
        if not chunk.strip():
            continue
        parts = chunk.split()
        opcode, values = parts[0], parts[1:]
        if opcode == "bm":
            record.best_moves.extend(values)
        elif opcode == "am":
            record.avoid_moves.extend(values)
        elif opcode == "dm" and values:
            record.mate_in = int(values[0])
        elif opcode == "id":
            record.identifier = " ".join(values).strip('"')
    return record


def load_epd(path: str | Path) -> list[EpdRecord]:
    """Parse every record in an EPD file, skipping blanks and comments."""
    records = []
    for line in Path(path).read_text().splitlines():
        record = parse_epd(line)
        if record is not None:
            records.append(record)
    return records
