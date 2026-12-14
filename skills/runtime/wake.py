"""The wait (skills/docs/skills.md): stay still for the step's seconds; with the dispatcher's wake set in
GO2_WAKE_ON, ask the vision service every WAKE_INTERVAL_S and end on the first entry seen. Standard library,
contract, vision's client surface and skills only."""

from __future__ import annotations

import json
import os
import sys
import time

from contract import backend
from contract.env import WAKE_ON
from contract.runtime import SkillOutcome, ms_since
from services.vision import client, protocol
from services.vision.protocol import CameraUnavailable, DetectorError
from skills.runtime import faults

WAKE_INTERVAL_S = 1.0  # start to start; about twice CAMERA_TIMEOUT_S (services/vision/docs/vision.md) (tunable)
REPLY_WAIT_S = 5.0  # one check's reply wait, cut to the time left in the wait (tunable)
MIN_CHECK_S = 0.5  # no check starts with less time left: a warm check takes about 0.2 s (tunable)
CONFIDENCE_DECIMALS = 2


def wake_set() -> list[tuple[str, float | None]]:
    """The step's wake_on entries as (class, within_m), from GO2_WAKE_ON; empty when unset."""
    raw = os.environ.get(WAKE_ON)
    return [(e["class"], e.get("within_m")) for e in json.loads(raw)] if raw else []


def _check(entries: list[tuple[str, float | None]], wait_s: float) -> dict | None:
    """One detect_many request; the first entry met as observations, else None. Raises DetectorError."""
    if faults.injected_error():
        raise CameraUnavailable("injected camera fault")
    with client.connect(client.socket_path()) as conn:
        found = client.detect_many(conn, [c for c, _ in entries], wait_s)
    for name, within_m in entries:
        r = found[name]
        if r.found and (within_m is None or (r.distance_m is not None and r.distance_m <= within_m)):
            conf = None if r.confidence is None else round(float(r.confidence), CONFIDENCE_DECIMALS)
            return {"woke_on": name, "angle_deg": r.angle_deg, "distance_m": r.distance_m, "confidence": conf}
    return None


def wait(seconds: float) -> SkillOutcome:
    """Wait ``seconds`` on the backend's clock; with a wake set, check every WAKE_INTERVAL_S and stop at a hit.
    A failed check is counted in ``wake_failed`` and the wait goes on."""
    entries = wake_set()
    t = time.monotonic()
    waited = 0.0  # seconds of the wait; a check's own time counts unscaled on the stub
    obs: dict = {}
    checks = failed = 0
    while waited < seconds:
        spent = 0.0
        if entries and seconds - waited >= MIN_CHECK_S:
            c0 = time.monotonic()
            checks += 1
            try:
                hit = _check(entries, min(REPLY_WAIT_S, seconds - waited))
            except DetectorError as e:
                hit = None
                failed += 1
                print(f"wake check {checks} failed: {protocol.error_message(e)}", file=sys.stderr)
            spent = time.monotonic() - c0
            waited += spent
            if hit is not None:
                obs = hit
                break
        gap = min(WAKE_INTERVAL_S - spent, seconds - waited) if spent else seconds - waited
        if gap > 0:
            backend.sleep(gap)
            waited += gap
    if entries:
        obs = {**({"woke_on": None} if not obs else obs), "wake_checks": checks, "wake_failed": failed}
    return SkillOutcome.ok(observations={"waited_s": round(waited, 1), **obs}, timing={"exec_ms": ms_since(t)})
