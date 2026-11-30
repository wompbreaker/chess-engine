"""Entry point: ``python -m engine``.

With no arguments this speaks UCI on stdin/stdout. A few subcommands are accepted for
convenience so common debugging does not require typing into the protocol loop.
"""

import sys

from .uci import UciEngine, loop


def main() -> int:
    args = sys.argv[1:]
    if not args:
        loop()
        return 0

    engine = UciEngine()
    command = args[0]
    if command == "perft":
        engine.cmd_perft(args[1:])
    elif command == "bench":
        engine.cmd_bench(args[1:])
    elif command == "d":
        engine.cmd_display()
    else:
        print("usage: python -m engine [perft <depth> | bench <depth> | d]", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
