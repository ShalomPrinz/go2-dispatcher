"""YOLO on one image (services/vision/docs/vision.md#object-detection)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from services.sdk import boxes
from services.sdk.result import DetectResult

IMGSZ = 640
CONF = 0.4


def load(weights: str) -> Any:
    """The model in the ``weights`` file; check that it exists first, or ultralytics downloads it."""
    from ultralytics import YOLO

    return YOLO(weights)


def detect(model: Any, image: Any, targets: Sequence[str]) -> dict[str, DetectResult]:
    """One predict for all ``targets``; each one's result is its most confident box."""
    height, width = image.shape[:2]
    best: dict[str, tuple[float, ...]] = {}  # target -> (confidence, x1, y1, x2, y2)
    for res in model.predict(image, imgsz=IMGSZ, conf=CONF, verbose=False):
        for box in res.boxes:
            name = res.names[int(box.cls[0])]
            if name not in targets:
                continue
            conf = float(box.conf[0])
            if name not in best or conf > best[name][0]:
                best[name] = (conf, *[float(v) for v in box.xyxy[0].tolist()])
    results = {}
    for target in targets:
        if target not in best:
            results[target] = DetectResult(found=False)
            continue
        conf, x1, _, x2, y2 = best[target]
        results[target] = boxes.classify_box((x1 + x2) / 2.0, y2, width, height, conf)
    return results
