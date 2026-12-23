"""Detection in the skill's own process (skills/openclaw/docs/openclaw.md): load YOLO, read one front-camera frame
and look for the target, on every call, with the calls in services/sdk."""

from __future__ import annotations

import os
import sys
import time

from services.sdk import camera, yolo

from .dds import init_dds
from .interface import Detection, ErrorCode, VisionError, describe_exception
from .values import YOLO_WEIGHTS


def _ms_since(t: float) -> float:
    return round((time.monotonic() - t) * 1000.0, 3)


def _log_failed(attempt: int, reason: str) -> None:
    print(f"camera grab attempt {attempt} failed: {reason}", file=sys.stderr, flush=True)


def detect(target: str, wait_s: float) -> Detection:
    """Look once for ``target``; raises VisionError. ``wait_s`` is this system's service reply wait, unused here."""
    del wait_s
    if not os.path.isfile(YOLO_WEIGHTS):  # never let ultralytics download weights
        raise VisionError(ErrorCode.WEIGHTS_MISSING, f"YOLO weights file not found: {YOLO_WEIGHTS}", {})
    t = time.monotonic()
    try:
        model = yolo.load(YOLO_WEIGHTS)
    except Exception as e:
        raise VisionError(ErrorCode.DETECTOR_ERROR, describe_exception(e), {"load_ms": _ms_since(t)}) from e
    timing = {"load_ms": _ms_since(t)}
    t = time.monotonic()
    try:
        init_dds()
        image = camera.decode(camera.grab(camera.video_client(), _log_failed))
        found = None if image is None else yolo.detect(model, image, [target])[target]
    except camera.GrabFailed as e:
        raise VisionError(ErrorCode.CAMERA_UNAVAILABLE, str(e), {**timing, "exec_ms": _ms_since(t)}) from e
    except Exception as e:
        raise VisionError(ErrorCode.DETECTOR_ERROR, describe_exception(e), {**timing, "exec_ms": _ms_since(t)}) from e
    timing["exec_ms"] = _ms_since(t)
    if found is None:
        raise VisionError(ErrorCode.BAD_FRAME, "camera frame could not be decoded", timing)
    return Detection(found.found, found.angle_deg, found.distance_m, found.confidence, timing)
