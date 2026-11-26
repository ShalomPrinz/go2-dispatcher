"""The stub camera's projection and the box classification (services/vision/docs/vision.md)."""

from __future__ import annotations

import math

import pytest

from contract.stub import WorldObject
from services.backend import stub_state
from services.vision import boxes
from services.vision.detectors import stub

BOTTLE_HEIGHT_M = 0.25
H = stub.CAMERA_HEIGHT_PX


def bottle_at(depth: float, left: float = 0.0) -> WorldObject:
    """A ``BOTTLE_HEIGHT_M`` bottle at floor depth ``depth`` ahead of the lens and ``left`` metres to the left."""
    return WorldObject(x=stub.CAMERA_OFFSET_M + depth, y=left, height_m=BOTTLE_HEIGHT_M)


def test_floor_distance_from_calibration_rows():
    for row, metres in ((930, 1.0), (728, 2.0), (619, 4.0)):  # the supervised chair calibration
        assert boxes.floor_distance_m(row, H) == pytest.approx(metres, rel=0.06)


def test_floor_distance_frame_edge_and_horizon():
    nearest = boxes.floor_distance_m(H, H)
    assert nearest is not None
    assert nearest == pytest.approx(0.74, abs=0.01)
    assert boxes.floor_distance_m(H - 1, H) == nearest  # within the edge margin
    assert (boxes.floor_distance_m(H - 50, H) or 0) > nearest
    horizon = boxes.CY_PX - boxes.F_PX * math.tan(boxes.PITCH_RAD)
    assert boxes.floor_distance_m(horizon - 1, H) is None
    assert boxes.floor_distance_m(100, H) is None


def test_floor_distance_scales_with_frame_size():
    assert boxes.floor_distance_m(728 / 2, H / 2) == pytest.approx(boxes.floor_distance_m(728, H))


def test_project_agrees_with_formula_position_and_confidence():
    for depth in (1.0, 2.0, 4.0):
        r = stub.project(stub_state.Pose(), bottle_at(depth))
        assert r.distance_m == pytest.approx(depth, abs=0.01)
        assert r.position == "center"
    assert stub.project(stub_state.Pose(), bottle_at(1.0, left=0.2)).position == "left"
    assert stub.project(stub_state.Pose(), bottle_at(1.0, left=-0.2)).position == "right"
    near = stub.project(stub_state.Pose(), bottle_at(0.3))  # bottom below the frame: nearest floor distance
    assert near.distance_m == pytest.approx(0.74, abs=0.01)
    assert near.confidence is not None
    assert stub.CONFIDENCE_MIN < near.confidence <= stub.CONFIDENCE_MAX
    facing_left = stub_state.Pose(0.0, 0.0, math.pi / 2)  # the same bottle, seen after a left turn
    assert stub.project(facing_left, WorldObject(0.0, 2.3, BOTTLE_HEIGHT_M)).position == "center"


def test_project_not_found():
    for obj in (bottle_at(-1.0), bottle_at(1.0, left=2.0), bottle_at(400.0)):  # behind, outside the FOV, too small
        assert not stub.project(stub_state.Pose(), obj).found


def test_classify_box_position_and_horizon():
    r = boxes.classify_box(0.39, 930, H, 0.876)
    assert (r.position, r.distance_m, r.confidence) == ("left", pytest.approx(1.02), 0.88)
    assert boxes.classify_box(0.61, 930, H, 0.5).position == "right"
    edges = (boxes.classify_box(x, 930, H, 0.5) for x in (boxes.LEFT_MAX_X, boxes.RIGHT_MIN_X))
    assert [r.position for r in edges] == ["center"] * 2  # thresholds are strict
    above = boxes.classify_box(0.5, 400, H, 0.5)
    assert above.found and above.distance_m is None
