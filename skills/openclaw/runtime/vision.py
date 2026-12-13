"""Detection in the skill's own process (skills/openclaw/docs/openclaw.md). Placeholder until the direct runtime
is built."""

from __future__ import annotations

from .interface import Detection


def detect(target: str, wait_s: float) -> Detection:
    raise NotImplementedError("direct runtime not built yet")
