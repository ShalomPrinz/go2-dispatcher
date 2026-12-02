"""Poll helper for tests that wait on another process (tests/docs/testing.md)."""

from __future__ import annotations

import time
from collections.abc import Callable


def wait_until(predicate: Callable[[], object], timeout: float, interval: float) -> bool:
    """Poll `predicate` every `interval` s: True once it is truthy, False after `timeout` s; callers assert."""
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() >= deadline:
            return False
        time.sleep(interval)
    return True
