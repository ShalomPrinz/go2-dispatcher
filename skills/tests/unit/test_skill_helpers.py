"""Shared skill helpers in process: policy and run_skill (skills/docs/skills.md); the runtime itself is tested in
contract/tests/unit/test_runtime.py. One subprocess case per mechanism stays in tests/integration."""

from __future__ import annotations

import math
import sys

import pytest

from contract import env, process, runtime
from contract.policy import MotionCost
from contract.schema import RobotState
from services.robot import client as robot_client
from skills import sit, turn, walk
from skills.runtime import motion, runner
from skills.sit import settings as sit_settings
from skills.turn import settings as turn_settings
from skills.turn import skill as turn_skill
from skills.walk import settings as walk_settings
from skills.walk import skill as walk_skill


def test_policy_resolves_constants_and_functions():
    p = {"direction": "forward", "distance_m": 1.5}
    walk_s = 1.5 / walk_skill.VELOCITY_MPS * walk_settings.CAP_FACTOR + walk_settings.CAP_S
    assert walk.POLICY.timeout_s(p) == motion.MOTION_BASE_S + motion.MOTION_FACTOR * walk_s
    turn_s = math.radians(90) / turn_skill.YAW_RATE_RPS * turn_settings.CAP_FACTOR + turn_settings.CAP_S
    turn_timeout = motion.MOTION_BASE_S + motion.MOTION_FACTOR * turn_s
    assert turn.POLICY.timeout_s({"direction": "left", "angle_deg": 90}) == turn_timeout
    assert walk.POLICY.motion_cost(p) == MotionCost(distance_m=1.5)
    assert sit.POLICY.timeout_s({}) == sit_settings.TIMEOUT_S
    assert sit.POLICY.motion_cost({}) == MotionCost()
    assert type(MotionCost(rotation_deg=90).rotation_deg) is float


def test_run_skill_keeps_state_sampled_before_an_exception(monkeypatch):
    """run_skill samples through the robot service; the state taken before the body raised survives."""
    state = RobotState(t=1.0, backend="stub", posture="standing", body_height=0.32)
    monkeypatch.setattr(robot_client.session, "read_state", lambda: state)
    monkeypatch.setattr(robot_client.session, "client", lambda: None)  # connected
    monkeypatch.setenv(env.BACKEND, "stub")
    monkeypatch.setattr(process, "capture_stdout", lambda: None)
    monkeypatch.setattr(sys, "argv", ["walk", "{}"])
    sent = []

    def emit(skill, outcome, states, total_ms, setup):
        sent.append(runtime.build_response(skill, outcome, states, total_ms, setup=setup))
        raise SystemExit

    def body(params):
        raise RuntimeError("boom\nsecond line")

    monkeypatch.setattr(runtime, "emit", emit)
    with pytest.raises(SystemExit):
        runner.run_skill(walk.POLICY, body)
    response = sent[0]
    assert response.error is not None and response.error.message == "RuntimeError: boom"
    assert (response.state_before, response.state_after) == (state, None)
    assert list(response.timing) == ["state_ms", "total_ms"]
