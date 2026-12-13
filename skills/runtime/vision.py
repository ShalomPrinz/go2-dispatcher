"""The skills' call to the vision service (services/vision/docs/vision.md): connect, one detect request with the
stub's error fault, the reply or a VisionError with the step's timing. Standard library, contract, vision's client
surface and skills only."""

from __future__ import annotations

import time
from dataclasses import dataclass

from contract.runtime import ms_since
from contract.schema import ErrorCode
from services.vision import client, protocol
from services.vision.protocol import CameraUnavailable, DetectorError
from skills.runtime import faults


@dataclass(frozen=True)
class Detection:
    """One detect reply (fields as protocol.DetectResult) and its ``connect_ms`` and ``exec_ms``."""

    found: bool
    angle_deg: float | None
    distance_m: float | None
    confidence: float | None
    timing: dict


class VisionError(Exception):
    """The vision service could not answer: the skill error code, its message and the timing so far."""

    def __init__(self, code: ErrorCode, message: str, timing: dict) -> None:
        super().__init__(message)
        self.code, self.message, self.timing = code, message, timing


def detect(target: str, wait_s: float) -> Detection:
    """Connect to the vision service and ask it for ``target``; the step's error fault fails the request after the
    connect, as a CameraUnavailable. Raises VisionError."""
    t = time.monotonic()
    try:
        conn = client.connect(client.socket_path())
    except DetectorError as e:
        raise VisionError(e.code, protocol.error_message(e), {"connect_ms": ms_since(t)}) from e
    timing = {"connect_ms": ms_since(t)}
    t = time.monotonic()
    try:
        with conn:
            if faults.injected_error():
                raise CameraUnavailable("injected camera fault")
            found = client.detect(conn, target, wait_s)
    except DetectorError as e:
        timing["exec_ms"] = ms_since(t)
        raise VisionError(e.code, protocol.error_message(e), timing) from e
    timing["exec_ms"] = ms_since(t)
    return Detection(bool(found.found), found.angle_deg, found.distance_m, found.confidence, timing)
