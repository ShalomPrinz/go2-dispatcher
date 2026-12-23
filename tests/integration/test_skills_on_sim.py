"""The walk and turn skills driven through the robot service motion loop on the sim (services/robot/docs/service.md)."""

from __future__ import annotations

import math
import threading

import pytest

from contract.env import STUB_FAULT, STUB_STATE_FILE, STUB_TIME_SCALE
from services.backend import stub_state
from services.robot.backends import NoArmHook
from services.robot.backends import sim as sim_backend
from services.robot.protocol import MoveTarget
from services.robot.service import motion
from services.robot.state_store import StateStore
from services.sdk.constants import CMD_PERIOD_S
from skills.turn import settings as turn_settings
from skills.turn import skill as turn
from skills.walk import settings as walk_settings
from skills.walk import skill as walk
from tests.helpers.fake_clock import Clock


@pytest.fixture
def state(tmp_path, monkeypatch):
    """A stub with its state file in tmp_path, no time scale, no fault and no running command."""
    path = tmp_path / "logs" / "stub_state.json"
    monkeypatch.setenv(STUB_STATE_FILE, str(path))
    monkeypatch.setenv(STUB_TIME_SCALE, "0")
    monkeypatch.delenv(STUB_FAULT, raising=False)
    return path


def run_move(vx: float, vy: float, vyaw: float, duration_s: float, target=None, *, publish: bool) -> dict:
    """One move primitive on the robot service's loop over SimRobot; ``publish``: a state after every tick, as the
    sim service does, else no state at all."""
    sim, store = sim_backend.SimRobot(), StateStore(lambda msg: msg, clock=Clock())

    def wait(seconds, abort):
        sim.wait(seconds, abort)
        if publish:
            store.put(sim_backend.sample_state())

    if publish:
        store.put(sim_backend.sample_state())
    m = motion.Motion(sim, wait, store, NoArmHook())
    threading.Thread(target=m._loop, daemon=True).start()
    job = motion.Job(run=m.move(vx, vy, vyaw, duration_s, target))
    m._jobs.put(job)
    assert job.done.wait(5) and job.reply is not None
    return job.reply


def test_stub_walk_covers_its_distance_open_and_closed_loop(state):
    params, d = {"distance_m": 2.4}, 2.4
    target, cap_s = (
        MoveTarget(distance_m=d, lead_s=walk_settings.LEAD_S),
        walk_settings.MOVE.cap(walk.nominal_s(params)),
    )
    tick_m = CMD_PERIOD_S * walk.VELOCITY_MPS
    run_move(walk.VELOCITY_MPS, 0.0, 0.0, cap_s, target, publish=False)  # no position: open loop
    pose = stub_state.read_state(state).pose
    assert (pose.x, pose.y, pose.yaw) == pytest.approx((d, 0.0, 0.0))
    stub_state.reset("standing", state)
    reply = run_move(walk.VELOCITY_MPS, 0.0, 0.0, cap_s, target, publish=True)
    assert reply["duration_s"] < cap_s  # stopped on the measured distance, before the cap
    assert (
        d - motion.DISTANCE_STOP_MARGIN_M
        <= reply["measured"]["distance_m"]
        < d - motion.DISTANCE_STOP_MARGIN_M + tick_m
    )


def test_stub_turn_covers_its_angle_open_and_closed_loop(state):
    params, yaw = {"angle_deg": 90.0}, math.radians(90.0)
    target, cap_s = MoveTarget(yaw_rad=yaw, lead_s=turn_settings.LEAD_S), turn_settings.MOVE.cap(turn.nominal_s(params))
    tick_rad = CMD_PERIOD_S * turn.YAW_RATE_RPS
    run_move(0.0, 0.0, turn.YAW_RATE_RPS, cap_s, target, publish=False)  # no yaw: open loop
    assert stub_state.read_state(state).pose.yaw == pytest.approx(yaw, abs=tick_rad / 2)  # whole periods
    stub_state.reset("standing", state)
    reply = run_move(0.0, 0.0, turn.YAW_RATE_RPS, cap_s, target, publish=True)
    assert reply["duration_s"] < cap_s  # stopped on the measured yaw, before the cap
    assert yaw - motion.YAW_STOP_MARGIN_RAD <= reply["measured"]["yaw_rad"] < yaw + tick_rad
