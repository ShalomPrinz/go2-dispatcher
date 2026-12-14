"""Detection in the skill's own process (skills/openclaw/docs/openclaw.md): load YOLO, read one front-camera
frame and turn the best box into angle and distance with the copied boxes.py, on every call."""

from __future__ import annotations

import os
import sys
import time
from typing import Any

from . import sdk
from .interface import Detection, ErrorCode, VisionError, describe_exception
from .values import CAMERA_TIMEOUT_S, CONF, GRAB_ATTEMPTS, IMGSZ, YOLO_WEIGHTS


def _ms_since(t: float) -> float:
    return round((time.monotonic() - t) * 1000.0, 3)


def _grab() -> bytes:
    """The JPEG bytes of one frame; a failed grab is retried up to GRAB_ATTEMPTS times."""
    sdk.init_dds()
    from unitree_sdk2py.go2.video.video_client import VideoClient

    video = VideoClient()
    video.SetTimeout(CAMERA_TIMEOUT_S)
    video.Init()
    reason = ""
    for attempt in range(1, GRAB_ATTEMPTS + 1):
        code, data = video.GetImageSample()
        if code == 0 and data:
            return bytes(data)
        reason = f"GetImageSample returned {code}" if code != 0 else "GetImageSample returned no data"
        print(f"camera grab attempt {attempt} failed: {reason}", file=sys.stderr, flush=True)
    raise VisionError(ErrorCode.CAMERA_UNAVAILABLE, reason, {})


def _best_box(model: Any, image: Any, target: str) -> tuple[float, ...] | None:
    """(confidence, x1, y1, x2, y2) of the most confident ``target`` box, or None."""
    best = None
    for res in model.predict(image, imgsz=IMGSZ, conf=CONF, verbose=False):
        for box in res.boxes:
            conf = float(box.conf[0])
            if res.names[int(box.cls[0])] == target and (best is None or conf > best[0]):
                best = (conf, *[float(v) for v in box.xyxy[0].tolist()])
    return best


def detect(target: str, wait_s: float) -> Detection:
    """Look once for ``target``; raises VisionError. ``wait_s`` is this system's service reply wait, unused here."""
    del wait_s
    if not os.path.isfile(YOLO_WEIGHTS):  # never let ultralytics download weights
        raise VisionError(ErrorCode.WEIGHTS_MISSING, f"YOLO weights file not found: {YOLO_WEIGHTS}", {})
    t = time.monotonic()
    try:
        from ultralytics import YOLO

        model = YOLO(YOLO_WEIGHTS)
    except Exception as e:
        raise VisionError(ErrorCode.DETECTOR_ERROR, describe_exception(e), {"load_ms": _ms_since(t)}) from e
    timing = {"load_ms": _ms_since(t)}
    t = time.monotonic()
    try:
        import cv2
        import numpy as np

        image = cv2.imdecode(np.frombuffer(_grab(), dtype=np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            raise VisionError(ErrorCode.BAD_FRAME, "camera frame could not be decoded", {})
        best = _best_box(model, image, target)
    except VisionError as e:
        raise VisionError(e.code, e.message, {**timing, "exec_ms": _ms_since(t)}) from e
    except Exception as e:
        raise VisionError(ErrorCode.DETECTOR_ERROR, describe_exception(e), {**timing, "exec_ms": _ms_since(t)}) from e
    timing["exec_ms"] = _ms_since(t)
    if best is None:
        return Detection(False, None, None, None, timing)
    from . import boxes  # pyright: ignore[reportAttributeAccessIssue]  # the generator copies it into the catalog

    height, width = image.shape[:2]
    conf, x1, _, x2, y2 = best
    found = boxes.classify_box((x1 + x2) / 2.0, y2, width, height, conf)
    return Detection(True, found.angle_deg, found.distance_m, found.confidence, timing)
