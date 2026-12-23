"""One front-camera frame (services/vision/docs/vision.md#object-detection); DDS is already initialised."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

CAMERA_TIMEOUT_S = 0.5  # per grab attempt (tunable)
GRAB_ATTEMPTS = 2


class GrabFailed(Exception):
    """Every grab attempt failed; the message is the last reason."""


def video_client() -> Any:
    from unitree_sdk2py.go2.video.video_client import VideoClient

    client = VideoClient()
    client.SetTimeout(CAMERA_TIMEOUT_S)
    client.Init()
    return client


def grab(video: Any, on_failed: Callable[[int, str], None]) -> bytes:
    """The JPEG bytes of one frame, tried GRAB_ATTEMPTS times; ``on_failed`` gets each failed attempt's number and
    reason."""
    reason = ""
    for attempt in range(1, GRAB_ATTEMPTS + 1):
        code, data = video.GetImageSample()
        if code == 0 and data:
            return bytes(data)
        reason = f"GetImageSample returned {code}" if code != 0 else "GetImageSample returned no data"
        on_failed(attempt, reason)
    raise GrabFailed(reason)


def decode(data: bytes) -> Any:
    """The image of a grabbed frame, or None if it cannot be decoded."""
    import cv2
    import numpy as np

    return cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
