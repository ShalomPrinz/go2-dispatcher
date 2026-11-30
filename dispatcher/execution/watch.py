"""The watch: one vision request for a plan's watched classes after a step (dispatcher/docs/loop-and-context.md)."""

from __future__ import annotations

import threading
import time
from collections.abc import Sequence

from contract.schema import ErrorCode
from services.vision import client, protocol
from services.vision.protocol import DetectorError

from ..models import Sighting, SkillError, WatchResult
from .vision_service import VisionSupervisor

REPLY_WAIT_S = 5.0  # as detect_object: camera grab with its retry + inference (tunable)
STOPPED_MESSAGE = "stopped before detection"


def look(
    vision: VisionSupervisor, socket: str, targets: Sequence[str], stop_event: threading.Event, limit_s: float
) -> WatchResult:
    """Wait for the vision service, then ask it for ``targets`` in one request, all within ``limit_s``.
    Never raises: a detector error is the result's ``error``."""
    t0 = time.monotonic()

    def result(seen: dict[str, Sighting | None] | None, error: SkillError | None = None) -> WatchResult:
        return WatchResult(seen=seen, duration_ms=(time.monotonic() - t0) * 1000.0, error=error)

    limit_s -= vision.ensure_ready(stop_event, limit_s)
    if stop_event.is_set():  # the robot is still; the loop ends the task next
        return result(None, SkillError(code=ErrorCode.VISION_UNAVAILABLE.value, message=STOPPED_MESSAGE))
    try:
        with client.connect(socket) as conn:
            found = client.detect_many(conn, targets, min(REPLY_WAIT_S, max(limit_s, 0.0)))
    except DetectorError as e:
        return result(None, SkillError(code=ErrorCode(e.code).value, message=protocol.error_message(e)))
    seen: dict[str, Sighting | None] = {}
    for target in dict.fromkeys(targets):  # in the plan's order, not the reply's
        r = found[target]
        seen[target] = (
            Sighting(angle_deg=r.angle_deg, distance_m=r.distance_m, confidence=r.confidence) if r.found else None
        )
    return result(seen)
