"""Turn a detection box into position and ground-plane distance, shared by the real and stub detectors
(services/vision/docs/vision.md). Standard library and services.vision.protocol only."""

from __future__ import annotations

import math

from services.vision.protocol import DetectResult

LEFT_MAX_X = 0.4  # box centre x fraction < this -> left (tunable)
RIGHT_MIN_X = 0.6  # > this -> right, else center (tunable)
CONFIDENCE_DECIMALS = 2
DISTANCE_DECIMALS = 2

# Camera model, calibrated on 1920x1080 frames; other sizes scale by frame height / REF_HEIGHT_PX.
REF_HEIGHT_PX = 1080
CAM_HEIGHT_M = 0.38  # lens height above the floor (tunable)
F_PX = 1108.0  # focal length (tunable)
CY_PX = 540.0  # principal point row (tunable)
PITCH_RAD = math.radians(1.05)  # camera pitch down from horizontal (tunable)
EDGE_MARGIN_PX = 2.0  # a box bottom this close to the bottom frame edge counts as touching it (tunable)


def floor_distance_m(y2_px: float, frame_height_px: float) -> float | None:
    """Metres from the lens along the floor to a box bottom row: the nearest visible floor distance when the
    box touches the bottom frame edge, None at or above the horizon."""
    s = frame_height_px / REF_HEIGHT_PX
    row = min(y2_px, frame_height_px)
    if y2_px >= frame_height_px - EDGE_MARGIN_PX * s:
        row = frame_height_px
    angle = math.atan((row - CY_PX * s) / (F_PX * s)) + PITCH_RAD
    return CAM_HEIGHT_M / math.tan(angle) if angle > 0 else None


def bottom_row_px(distance_m: float, frame_height_px: float) -> float:
    """The box bottom row of an object meeting the floor ``distance_m`` ahead of the lens (inverse of the above)."""
    s = frame_height_px / REF_HEIGHT_PX
    return CY_PX * s + F_PX * s * math.tan(math.atan(CAM_HEIGHT_M / distance_m) - PITCH_RAD)


def classify_box(cx_frac: float, y2_px: float, frame_height_px: float, confidence: float) -> DetectResult:
    """A found result from a box's centre-x fraction of the image width, bottom row and the frame height in pixels."""
    position = "left" if cx_frac < LEFT_MAX_X else "right" if cx_frac > RIGHT_MIN_X else "center"
    distance = floor_distance_m(y2_px, frame_height_px)
    return DetectResult(
        found=True,
        position=position,
        distance_m=None if distance is None else round(distance, DISTANCE_DECIMALS),
        confidence=round(confidence, CONFIDENCE_DECIMALS),
    )
