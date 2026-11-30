"""The stub's front camera (services/vision/docs/vision.md): a pinhole camera over the objects placed in the stub world,
at the pose in the stub state file."""

from __future__ import annotations

import math
from collections.abc import Sequence

from contract.backend import stub_sleep
from contract.stub import WorldObject, objects
from services.backend.stub_state import Pose, read_state
from services.vision import boxes
from services.vision.protocol import DetectResult

DETECT_S = 0.5

# Simulated front camera (services/vision/docs/vision.md): the real camera model of services/vision/boxes.py.
CAMERA_WIDTH_PX = 1920  # (tunable)
CAMERA_HEIGHT_PX = 1080  # (tunable)
CAMERA_OFFSET_M = 0.32  # lens ahead of the body centre (tunable)
HFOV_RAD = 2 * math.atan(CAMERA_WIDTH_PX / 2 / boxes.F_PX)
MIN_BOX_H = 0.04  # smaller boxes are not detected (tunable)
CONFIDENCE_MIN = 0.6  # at box height 0 (tunable)
CONFIDENCE_MAX = 0.95  # at box height 1 (tunable)


def project(pose: Pose, obj: WorldObject) -> DetectResult:
    """What the front camera at ``pose`` sees of ``obj``: a pinhole box classified like the real detector's."""
    cam_x = pose.x + CAMERA_OFFSET_M * math.cos(pose.yaw)
    cam_y = pose.y + CAMERA_OFFSET_M * math.sin(pose.yaw)
    dx, dy = obj.x - cam_x, obj.y - cam_y
    depth = dx * math.cos(pose.yaw) + dy * math.sin(pose.yaw)
    left = -dx * math.sin(pose.yaw) + dy * math.cos(pose.yaw)
    if depth <= 0 or abs(math.atan2(left, depth)) > HFOV_RAD / 2:
        return DetectResult(found=False)
    y2 = boxes.bottom_row_px(depth, CAMERA_HEIGHT_PX)
    top_angle = math.atan((boxes.CAM_HEIGHT_M - obj.height_m) / depth) - boxes.PITCH_RAD
    y1 = max(0.0, boxes.CY_PX + boxes.F_PX * math.tan(top_angle))
    h_frac = min(1.0, max(0.0, min(y2, CAMERA_HEIGHT_PX) - y1) / CAMERA_HEIGHT_PX)
    if h_frac < MIN_BOX_H:
        return DetectResult(found=False)
    cx_px = boxes.CX_PX - boxes.F_PX * (left / depth)  # positive angle (left) -> small column
    return boxes.classify_box(
        cx_px, y2, CAMERA_WIDTH_PX, CAMERA_HEIGHT_PX, CONFIDENCE_MIN + (CONFIDENCE_MAX - CONFIDENCE_MIN) * h_frac
    )


class StubDetector:
    """The vision service's stub camera; it applies no faults (skills/docs/skills.md)."""

    def warm_up(self) -> None:
        pass

    def detect(self, targets: Sequence[str]) -> dict[str, DetectResult]:
        stub_sleep(DETECT_S)  # one frame for all targets
        pose = read_state().pose
        world = objects()
        return {t: DetectResult(found=False) if t not in world else project(pose, world[t]) for t in targets}
