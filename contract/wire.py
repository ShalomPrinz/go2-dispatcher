"""What the vision and robot service protocols share (contract/docs/contract.md): JSON objects as UTF-8 bytes over
multiprocessing.connection on a Unix socket, never pickle. Standard library only."""

from __future__ import annotations

import json
from types import TracebackType
from typing import Protocol

__all__ = ["FAMILY", "Conn", "decode", "encode"]

FAMILY = "AF_UNIX"


class Conn(Protocol):
    """What callers use of a ``multiprocessing.connection`` connection (Client() and Listener.accept() return one)."""

    def send_bytes(self, buf: bytes, /) -> None: ...
    def recv_bytes(self, maxlength: int | None = None, /) -> bytes: ...
    def poll(self, timeout: float | None = 0.0, /) -> bool: ...
    def close(self) -> None: ...
    def __enter__(self) -> Conn: ...
    def __exit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None, /
    ) -> None: ...


def encode(message: dict) -> bytes:
    return json.dumps(message, separators=(",", ":"), allow_nan=False).encode("utf-8")


def decode(data: bytes) -> dict:
    """A JSON object; raises ValueError for anything else."""
    message = json.loads(data.decode("utf-8"))
    if not isinstance(message, dict):
        raise ValueError("message is not a JSON object")
    return message
