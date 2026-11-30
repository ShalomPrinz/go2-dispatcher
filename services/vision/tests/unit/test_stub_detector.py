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


def test_project_agrees_with_formula_angle_and_confidence():
    for depth in (1.0, 2.0, 4.0):
        r = stub.project(stub_state.Pose(), bottle_at(depth))
        assert r.distance_m == pytest.approx(depth, abs=0.01)
        assert r.angle_deg == 0.0
    left = stub.project(stub_state.Pose(), bottle_at(1.0, left=0.4)).angle_deg
    right = stub.project(stub_state.Pose(), bottle_at(1.0, left=-0.4)).angle_deg
    assert left == pytest.approx(math.degrees(math.atan(0.4 / 1.0)), abs=0.05)  # geometry: 0.4 m left at depth 1 m
    assert left is not None and right == -left
    near = stub.project(stub_state.Pose(), bottle_at(0.3))  # bottom below the frame: nearest floor distance
    assert near.distance_m == pytest.approx(0.74, abs=0.01)
    assert near.confidence is not None
    assert stub.CONFIDENCE_MIN < near.confidence <= stub.CONFIDENCE_MAX
    facing_left = stub_state.Pose(0.0, 0.0, math.pi / 2)  # the same bottle, seen after a left turn
    assert stub.project(facing_left, WorldObject(0.0, 2.3, BOTTLE_HEIGHT_M)).angle_deg == 0.0
    yaw = math.radians(25)  # a bottle 2 m dead ahead of the lens along the world x axis is 25 degrees to the right
    turned = stub_state.Pose(0.0, 0.0, yaw)
    lens = (stub.CAMERA_OFFSET_M * math.cos(yaw), stub.CAMERA_OFFSET_M * math.sin(yaw))
    assert stub.project(turned, WorldObject(lens[0] + 2.0, lens[1], BOTTLE_HEIGHT_M)).angle_deg == -25.0


def test_project_not_found():
    for obj in (bottle_at(-1.0), bottle_at(1.0, left=2.0), bottle_at(400.0)):  # behind, outside the FOV, too small
        assert not stub.project(stub_state.Pose(), obj).found


def test_angle_centre_sign_and_hand_value():
    assert boxes.angle_deg(960, 1920) == 0.0
    assert math.copysign(1.0, boxes.angle_deg(960, 1920)) == 1.0  # never -0.0
    assert boxes.angle_deg(960 - 1108, 1920) == 45.0  # tan 45 = 1: F_PX columns left of centre
    assert boxes.angle_deg(960 + 1108, 1920) == -45.0
    assert boxes.angle_deg(0, 1920) == 40.9  # atan(960 / 1108) = 40.9 degrees: the left image edge
    assert boxes.angle_deg(1920, 1920) == -40.9


def test_angle_dead_zone():
    def cx(deg):
        return 960 - 1108 * math.tan(math.radians(deg))

    inside = boxes.angle_deg(cx(19.9), 1920)
    assert inside == 0.0 and math.copysign(1.0, inside) == 1.0
    assert boxes.angle_deg(cx(-19.9), 1920) == 0.0
    assert math.copysign(1.0, boxes.angle_deg(cx(-19.9), 1920)) == 1.0
    assert boxes.angle_deg(cx(20.0), 1920) == 20.0
    assert boxes.angle_deg(cx(-20.0), 1920) == -20.0
    assert boxes.angle_deg(cx(20.2), 1920) == 20.2


def test_angle_scales_with_frame_width():
    assert boxes.angle_deg(0, 960) == boxes.angle_deg(0, 1920)  # the same edge at half the width
    assert boxes.angle_deg(100, 960) == boxes.angle_deg(200, 1920)


def test_classify_box_angle_and_horizon():
    r = boxes.classify_box(960 - 450, 930, 1920, H, 0.876)
    assert (r.angle_deg, r.distance_m, r.confidence) == (22.1, pytest.approx(1.02), 0.88)
    above = boxes.classify_box(960, 400, 1920, H, 0.5)
    assert above.found and above.distance_m is None


def test_stub_detector_answers_all_targets_from_one_pose(monkeypatch):
    monkeypatch.setattr(stub, "objects", lambda: {"bottle": bottle_at(1.0), "cup": bottle_at(2.0, left=0.4)})
    monkeypatch.setattr(stub, "stub_sleep", lambda s: None)
    monkeypatch.setattr(stub, "read_state", lambda: stub_state.StubState())
    out = stub.StubDetector().detect(["bottle", "cup", "chair"])
    assert list(out) == ["bottle", "cup", "chair"]
    assert out["bottle"].found and out["cup"].found and not out["chair"].found
