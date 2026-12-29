"""Turn the trainer's quantised weights into a network file that the engine can load.

The header describes the network, so that the engine can reject a wrong or damaged file.
docs/nnue.md has the format.

    python3 tools/nnue.py quantised.bin first.nnue --scale 240

The scale brings the scores to the size that the search's margins expect. Training with 400 does not
mean that 400 is right for playing: compare the scores with the hand-written evaluation.

The engine loads the result with `setoption name EvalFile value first.nnue`.
"""

from __future__ import annotations

import argparse
import struct
from pathlib import Path

INPUTS, HIDDEN = 768, 128
QA, QB = 255, 64
TRAINING_SCALE, MAX_SCALE = 400, 1000
FORMAT_VERSION = 1
FEATURE_WEIGHTS = (INPUTS + 1) * HIDDEN  # with the biases
WEIGHTS = FEATURE_WEIGHTS + 2 * HIDDEN + 1
#: The trainer pads its file to a multiple of 64 bytes.
PAYLOAD_SIZE = (2 * WEIGHTS + 63) // 64 * 64
#: The trainer clips weights to 1.98. The engine's integers cannot overflow within these limits.
MAX_FEATURE_WEIGHT, MAX_OUTPUT_WEIGHT = 505, 127


def fnv1a(data: bytes) -> int:
    value = 0xCBF29CE484222325
    for byte in data:
        value = (value ^ byte) * 0x100000001B3 % 2**64
    return value


def pack(payload: bytes, scale: int = TRAINING_SCALE) -> bytes:
    """The network file for the contents of `quantised.bin`."""
    if len(payload) != PAYLOAD_SIZE:
        raise ValueError(f"expected {PAYLOAD_SIZE} bytes, got {len(payload)}")
    if not 1 <= scale <= MAX_SCALE:
        raise ValueError(f"the scale must be from 1 to {MAX_SCALE}")
    weights = struct.unpack_from(f"<{WEIGHTS}h", payload)
    if max(map(abs, weights[:FEATURE_WEIGHTS])) > MAX_FEATURE_WEIGHT:
        raise ValueError(f"a weight of the first layer is beyond {MAX_FEATURE_WEIGHT}")
    if max(map(abs, weights[FEATURE_WEIGHTS:-1])) > MAX_OUTPUT_WEIGHT:
        raise ValueError(f"an output weight is beyond {MAX_OUTPUT_WEIGHT}")
    header = struct.pack(
        "<4sII4HIQ",
        b"CENN",
        FORMAT_VERSION,
        HIDDEN,
        QA,
        QB,
        scale,
        0,
        len(payload),
        fnv1a(payload),
    )
    return header + payload


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("quantised", type=Path, help="quantised.bin from the trainer")
    parser.add_argument("out", type=Path, help="the network file to write")
    parser.add_argument(
        "--scale", type=int, default=TRAINING_SCALE, help="centipawns for an output of 1"
    )
    args = parser.parse_args()
    try:
        network = pack(args.quantised.read_bytes(), args.scale)
    except ValueError as error:
        parser.error(str(error))
    args.out.write_bytes(network)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
