"""Entry point: ``python -m engine``.

With no arguments this speaks UCI on stdin/stdout. A few subcommands are accepted for
convenience so common debugging does not require typing into the protocol loop.
"""

import os
import sys

from .uci import UciEngine, _stdout_operation, loop


def main() -> int:
    """Parse command-line arguments and execute the corresponding engine command."""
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


def run() -> int:
    """Run the engine and handle common exit scenarios."""
    try:
        status = main()
        _stdout_operation(sys.stdout.flush)
    except BrokenPipeError:
        # The reader closed the pipe (`| head`, or a GUI exiting). Point stdout at
        # devnull so the interpreter's final flush cannot raise it again.
        with open(os.devnull, "w") as devnull:
            os.dup2(devnull.fileno(), sys.stdout.fileno())
        return 0
    except KeyboardInterrupt:
        return 130
    return status


if __name__ == "__main__":
    raise SystemExit(run())
