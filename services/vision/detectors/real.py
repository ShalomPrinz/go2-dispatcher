"""Real detector: front-camera frame + YOLO, run only inside the vision service (services/vision/docs/vision.md).

The camera and YOLO calls are in services/sdk; third-party imports there and here are inside functions, so importing
this module needs only the standard library. It reads the camera and never creates a SportClient.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Sequence
from typing import Any

from contract.env import YOLO_WEIGHTS
from services.backend import dds
from services.sdk import camera, yolo
from services.sdk.result import DetectResult
from services.vision.protocol import BadFrame, CameraUnavailable, WeightsMissing


def _log_retry(attempt: int, reason: str) -> None:
    if attempt < camera.GRAB_ATTEMPTS:
        print(f"vision service: camera grab retry after attempt {attempt}: {reason}", file=sys.stderr, flush=True)


class RealDetector:
    """YOLO and the VideoClient are created once and kept across requests; a part that failed is
    retried on the next detect()."""

    def __init__(self) -> None:
        self._model: Any = None
        self._video: Any = None

    def _load_model(self) -> Any:
        if self._model is None:
            weights = os.environ.get(YOLO_WEIGHTS, "")
            if not weights or not os.path.isfile(weights):
                # never let ultralytics download weights automatically
                raise WeightsMissing(f"YOLO weights file not found: {weights or '(unset)'}")
            self._model = yolo.load(weights)
        return self._model

    def _video_client(self) -> Any:
        if self._video is None:
            dds.init_dds()
            self._video = camera.video_client()
        return self._video

    def warm_up(self) -> None:
        """Load YOLO, run one predict on a blank image (the first predict is slow), open the camera client."""
        import numpy as np

        self._load_model().predict(
            np.zeros((yolo.IMGSZ, yolo.IMGSZ, 3), dtype=np.uint8), imgsz=yolo.IMGSZ, verbose=False
        )
        self._video_client()

    def _frame(self) -> Any:
        try:
            data = camera.grab(self._video_client(), _log_retry)
        except camera.GrabFailed as e:
            raise CameraUnavailable(str(e)) from None
        image = camera.decode(data)
        if image is None:
            raise BadFrame("camera frame could not be decoded")
        return image

    def detect(self, targets: Sequence[str]) -> dict[str, DetectResult]:
        model = self._load_model()
        return yolo.detect(model, self._frame(), targets)
