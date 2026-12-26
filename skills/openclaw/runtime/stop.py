"""SIGTERM in a skill process (skills/openclaw/docs/openclaw.md): raised in the main thread and remembered, so no
motion starts after it. Standard library only."""

from __future__ import annotations

import signal
from typing import Any, NoReturn

_requested = False


class Terminated(Exception):
    """SIGTERM arrived: raised in the main thread so a running move still sends StopMove."""


def _terminate(signum: int, frame: Any) -> NoReturn:
    global _requested
    _requested = True
    raise Terminated(f"signal {signum}")


def install() -> None:
    signal.signal(signal.SIGTERM, _terminate)


def check() -> None:
    """Called before a motion: raises Terminated if SIGTERM arrived and code in between swallowed the exception."""
    if _requested:
        raise Terminated("SIGTERM arrived before the motion")
