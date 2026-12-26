"""The command line. Without arguments the program is the MCP server; `stop` and `unlock` are for the human.
The server is imported only when it is needed: a stop has to be quick."""
from __future__ import annotations

import sys

from . import stop

USAGE = """usage: desktop-control           run the MCP server (stdio)
       desktop-control stop      stop the agent at once, until unlock
       desktop-control unlock    let the agent work again"""


def command(args: list[str]) -> None:
    """Run a command and exit; return if the server is to start."""
    if args == ["stop"]:
        raise SystemExit(stop.stop_command())
    if args == ["unlock"]:
        raise SystemExit(stop.unlock_command())
    if args in (["-h"], ["--help"]):
        print(USAGE)
        raise SystemExit(0)
    if args:
        print(f"unknown arguments: {' '.join(args)}\n{USAGE}", file=sys.stderr)
        raise SystemExit(2)


def main() -> None:
    command(sys.argv[1:])
    from .server import main as serve
    serve()


if __name__ == "__main__":
    main()
