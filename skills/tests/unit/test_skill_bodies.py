"""Skill bodies in process, with the service calls replaced: what each skill sends and how it maps the reply
(skills/docs/skills.md). Subprocess runs on the stub are in tests/integration."""

from __future__ import annotations

import math

import pytest

from contract.runtime import SkillOutcome
from services.robot.protocol import MoveTarget
from services.vision import client
from services.vision.protocol import DetectResult
from skills.detect_object import skill as detect_object
from skills.runtime import motion
from skills.turn import settings as turn_settings
from skills.turn import skill as turn
from skills.walk import settings as walk_settings
from skills.walk import skill as walk


@pytest.fixture
def moves(monkeypatch):
    """Record motion.move calls and answer ok with the service's own observations; the test sets the cap."""
    sent: list[tuple] = []

    def move(velocity, duration_s, target=None):
        sent.append((velocity, duration_s, target))
        return SkillOutcome.ok(observations={"duration_s": 1.0, "sdk_ret": 0}, timing={"exec_ms": 1})

    monkeypatch.setattr(motion, "move", move)
    return sent


@pytest.mark.parametrize(
    "direction, vx, vy", [("forward", 1, 0), ("backward", -1, 0), ("left", 0, 1), ("right", 0, -1)]
)
def test_walk_maps_direction_to_velocity_and_caps_the_move(moves, monkeypatch, direction, vx, vy):
    monkeypatch.setattr(motion, "_capped_move", walk_settings.MOVE)
    o = walk.body({"direction": direction, "distance_m": 1.2})
    v = walk.VELOCITY_MPS
    cap_s = 1.2 / v * walk_settings.CAP_FACTOR + walk_settings.CAP_S
    assert moves == [
        (motion.Velocity(vx * v, vy * v, 0.0), cap_s, MoveTarget(lead_s=walk_settings.LEAD_S, distance_m=1.2))
    ]
    assert o.observations == {"direction": direction, "distance_m": 1.2, "duration_s": 1.0, "sdk_ret": 0}


@pytest.mark.parametrize("direction, sign", [("left", 1), ("right", -1)])
def test_turn_maps_direction_to_yaw_sign_and_caps_the_move(moves, monkeypatch, direction, sign):
    monkeypatch.setattr(motion, "_capped_move", turn_settings.MOVE)
    o = turn.body({"direction": direction, "angle_deg": 90})
    yaw = math.radians(90)
    cap_s = yaw / turn.YAW_RATE_RPS * turn_settings.CAP_FACTOR + turn_settings.CAP_S
    target = MoveTarget(lead_s=turn_settings.LEAD_S, yaw_rad=sign * yaw)
    assert moves == [(motion.Velocity(0.0, 0.0, sign * turn.YAW_RATE_RPS), cap_s, target)]
    assert o.observations == {"direction": direction, "angle_deg": 90.0, "duration_s": 1.0, "sdk_ret": 0}


def test_unsupported_message_suggests_close_classes_only():
    expected = "'chiar' is not a detectable object. Closest supported: chair, car, carrot."
    assert detect_object.unsupported_message("chiar") == expected
    assert detect_object.unsupported_message("xyzzy") == "'xyzzy' is not a detectable object."


class FakeConn:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@pytest.mark.parametrize(
    "result, extra",
    [
        (DetectResult(True, 12.3, 1.5, 0.876), {"angle_deg": 12.3, "distance_m": 1.5, "confidence": 0.88}),
        (DetectResult(True, -4.0, None, 0.5), {"angle_deg": -4.0, "distance_m": None, "confidence": 0.5}),
        (DetectResult(False), {}),
    ],
    ids=["found", "found_above_horizon", "not_found"],
)
def test_detect_object_maps_the_result_into_observations(monkeypatch, result, extra):
    monkeypatch.delenv("GO2_STUB_FAULT", raising=False)
    asked: list[str] = []
    monkeypatch.setattr(client, "socket_path", lambda: "sock")
    monkeypatch.setattr(client, "connect", lambda path: FakeConn())
    monkeypatch.setattr(
        client, "detect_many", lambda conn, targets, wait_s: asked.extend(targets) or {targets[0]: result}
    )
    o = detect_object.body({"target": " Chair "})
    assert o.status == "ok" and asked == ["chair"]
    assert o.observations == {"target": "chair", "object_found": result.found, **extra}
    assert list(o.timing) == ["connect_ms", "exec_ms"]


def test_detect_object_refuses_an_unsupported_target_without_connecting(monkeypatch):
    monkeypatch.setattr(client, "connect", lambda path: pytest.fail("connected"))
    o = detect_object.body({"target": "Unicorn"})
    assert (o.error_code, o.error_message) == ("unsupported_object", detect_object.unsupported_message("unicorn"))
    assert o.observations == {"target": "unicorn"}
