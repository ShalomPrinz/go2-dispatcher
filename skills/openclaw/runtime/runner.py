"""run_skill, the main() of a catalog skill (skills/openclaw/docs/openclaw.md): params, the move limit, the state
reads and one JSON line in the response schema of contract/docs/contract.md."""

from __future__ import annotations

import json
import os
import signal
import sys
import time
import traceback
from collections.abc import Callable
from typing import Any, NoReturn

from .interface import ErrorCode, SkillOutcome, describe_exception
from .state import read_state
from .values import MOVE_LIMITS

SCHEMA_VERSION = 2


class Terminated(Exception):
    """SIGTERM arrived: raised in the main thread so a running move still sends StopMove."""


def _terminate(signum: int, frame: Any) -> NoReturn:
    raise Terminated(f"signal {signum}")


def beyond_limit(name: str, params: dict) -> SkillOutcome | None:
    """The move limit, the one param check: a move param above its SKILL.md maximum, or not above 0, fails without
    moving."""
    for param, limit in MOVE_LIMITS.get(name, {}).items():
        value = float(params[param])
        if not 0 < value <= limit:  # NaN fails too
            problem = f"above the maximum {limit:g}" if value > limit else "not above 0"
            message = f"{param} {value:g} is {problem}; the robot did not move"
            return SkillOutcome.error(ErrorCode.MOTION_REJECTED, message, observations={}, timing={})
    return None


class _States:
    """state_before and state_after, read in this process; a failed read is recorded and the skill goes on."""

    def __init__(self) -> None:
        self.read: dict[str, dict | None] = {"before": None, "after": None}
        self.errors: list[str] = []
        self.seconds = 0.0

    def take(self, label: str) -> None:
        t = time.monotonic()
        try:
            self.read[label] = read_state()
        except Exception as e:
            traceback.print_exc(file=sys.stderr)
            self.errors.append(f"{label}: {describe_exception(e)}")
        finally:
            self.seconds += time.monotonic() - t


def run_skill(name: str, body: Callable[[dict], SkillOutcome]) -> NoReturn:
    """Parse argv[1] as the params, check the move limit, read state_before, run ``body``, read state_after, print
    one JSON line and exit 0 if ok, else 1. Any exception, a missing or wrong param included, is ``exception``."""
    out = os.dup(1)
    os.dup2(2, 1)  # SDK prints go to stderr; the JSON line is the only stdout
    signal.signal(signal.SIGTERM, _terminate)
    t0 = time.monotonic()
    states = _States()
    try:
        params = json.loads(sys.argv[1])
        if not isinstance(params, dict):
            raise TypeError("params must be a JSON object")
        outcome = beyond_limit(name, params)
        if outcome is None:
            states.take("before")
            outcome = body(params)
            states.take("after")
    except Exception as e:
        traceback.print_exc(file=sys.stderr)
        outcome = SkillOutcome.error(ErrorCode.EXCEPTION, describe_exception(e), observations={}, timing={})
    timing = {**outcome.timing, "state_ms": round(states.seconds * 1000.0, 3)}
    timing["total_ms"] = round((time.monotonic() - t0) * 1000.0, 3)
    error = None
    if outcome.error_code is not None:
        error = {"code": str(outcome.error_code), "message": " ".join(str(outcome.error_message).split())}
    response = {
        "schema_version": SCHEMA_VERSION,
        "skill": name,
        "status": outcome.status,
        "observations": outcome.observations,
        "error": error,
        "state_before": states.read["before"],
        "state_after": states.read["after"],
        "state_error": "; ".join(states.errors) or None,
        "timing": {k: float(v) for k, v in timing.items()},
    }
    os.write(out, (json.dumps(response, ensure_ascii=False, separators=(",", ":")) + "\n").encode())
    sys.stderr.flush()
    os._exit(0 if outcome.status == "ok" else 1)  # SDK threads can hang interpreter shutdown
