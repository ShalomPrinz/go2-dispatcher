"""The stub camera's projection (services/vision/docs/vision.md)."""

from __future__ import annotations

import math

import pytest

from contract.stub import WorldObject
from services.backend import stub_state
from services.vision.detectors import stub

BOTTLE_HEIGHT_M = 0.25


def bottle_at(depth: float, left: float = 0.0) -> WorldObject:
    """A ``BOTTLE_HEIGHT_M`` bottle at floor depth ``depth`` ahead of the lens and ``left`` metres to the left."""
    return WorldObject(x=stub.CAMERA_OFFSET_M + depth, y=left, height_m=BOTTLE_HEIGHT_M)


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


def test_stub_detector_answers_all_targets_from_one_pose(monkeypatch):
    monkeypatch.setattr(stub, "objects", lambda: {"bottle": bottle_at(1.0), "cup": bottle_at(2.0, left=0.4)})
    monkeypatch.setattr(stub, "stub_sleep", lambda s: None)
    monkeypatch.setattr(stub, "read_state", lambda: stub_state.StubState())
    out = stub.StubDetector().detect(["bottle", "cup", "chair"])
    assert list(out) == ["bottle", "cup", "chair"]
    assert out["bottle"].found and out["cup"].found and not out["chair"].found
