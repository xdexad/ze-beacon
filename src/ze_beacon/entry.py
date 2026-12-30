"""Where the command starts. "beacon hook <agent>" runs inside other people's tools: it takes a short way, says nothing and
always succeeds."""

from __future__ import annotations

import sys


def main() -> int:
    argv = sys.argv[1:]
    if len(argv) == 2 and argv[0] == "hook" and argv[1] == "claude":
        try:
            from .hook import claude

            claude()
        except BaseException:  # an exit code other than 0 could stop an agent
            pass
        return 0
    from .cli import main as cli

    return cli(argv)
