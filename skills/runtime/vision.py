"""Shared helper for the skills that ask the vision service (services/vision/docs/vision.md): one detect request
on an open connection, with the stub's error fault. Standard library, contract, vision's client surface and skills
only."""

from __future__ import annotations

from typing import TYPE_CHECKING

from services.vision import client
from services.vision.protocol import CameraUnavailable, DetectResult
from skills.runtime import faults

if TYPE_CHECKING:
    from contract.wire import Conn


def detect(conn: Conn, target: str, wait_s: float) -> DetectResult:
    """``client.detect`` for one target; raises CameraUnavailable instead of asking if the step's fault is error."""
    if faults.injected_error():
        raise CameraUnavailable("injected camera fault")
    return client.detect(conn, target, wait_s)
