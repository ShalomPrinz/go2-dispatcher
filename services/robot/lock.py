"""The robot lock file (services/robot/docs/service.md): one robot service per log dir. The service holds it for its
lifetime; the fallback stop only asks whether one does. Standard library only."""

from __future__ import annotations

import fcntl
import os

_fd: int | None = None  # held for the process lifetime; the kernel releases it on any exit


def acquire(path: str) -> bool:
    """Take the exclusive lock on ``path`` for this process; False if another process holds it."""
    global _fd
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(fd)
        return False
    os.ftruncate(fd, 0)
    os.write(fd, f"{os.getpid()}\n".encode())
    _fd = fd
    return True


def held(path: str) -> bool:
    """True if a process holds the lock on ``path``; False if none does or the file does not open."""
    try:
        fd = os.open(path, os.O_RDWR)
    except OSError:
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    finally:
        os.close(fd)
    return False
