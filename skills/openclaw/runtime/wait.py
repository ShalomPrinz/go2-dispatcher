"""The wait in the catalog (skills/openclaw/docs/openclaw.md): a plain sleep, as OpenClaw has no wake_on. Standard
library only."""

from __future__ import annotations

import time

from .interface import SkillOutcome


def wait(seconds: float) -> SkillOutcome:
    """Wait ``seconds``; never touches the robot."""
    t = time.monotonic()
    time.sleep(seconds)
    return SkillOutcome.ok(
        observations={"waited_s": round(seconds, 1)}, timing={"exec_ms": round((time.monotonic() - t) * 1000.0, 3)}
    )
