"""The skills' side of motion in process: the mapping of the robot service's primitive replies to outcomes
(services/robot/docs/service.md). The service's motion loop is tested in
services/robot/tests/unit/test_motion_loop.py."""

from __future__ import annotations

import pytest

from contract import backend
from contract.faults import STUB_ERR_INJECTED
from services.robot import client as robot_client
from services.robot.client import Refused, ServiceUnavailable
from services.robot.protocol import MoveResult
from services.sdk.target import MoveTarget
from skills.runtime import motion


class FakeSession:
    def __init__(self, reply):
        self.reply = reply
        self.dropped = False
        self.calls: list[str] = []

    def client(self):
        return self

    def drop(self):
        self.dropped = True

    def move(self, *args, **kwargs):
        if isinstance(self.reply, BaseException):
            raise self.reply
        return self.reply

    def action(self, call, **kwargs):
        self.calls.append(call)
        if isinstance(self.reply, list):
            return self.reply.pop(0)
        return self.move()


@pytest.fixture
def session(monkeypatch):
    """Install a FakeSession answering ``reply``; record backend sleeps."""
    sleeps: list[float] = []
    monkeypatch.delenv("GO2_STUB_FAULT", raising=False)
    monkeypatch.setattr(backend, "sleep", sleeps.append)

    def install(reply):
        fake = FakeSession(reply)
        monkeypatch.setattr(robot_client, "session", fake)
        return fake, sleeps

    return install


@pytest.mark.parametrize(
    "result, code, message, sdk_ret",
    [
        (MoveResult(2.0, 0, 0), None, None, 0),
        (MoveResult(0.2, 7, 5), "sdk_error", "Move returned 7; StopMove returned 5", 7),
        (MoveResult(0.3, 0, 4), "sdk_error", "StopMove returned 4", 4),
    ],
    ids=["ok", "move_fails", "stop_fails"],
)
def test_move_outcome(session, result, code, message, sdk_ret):
    session(result)
    o = motion.move(motion.Velocity(0.3, 0, 0), 2.0)
    assert (o.error_code, o.error_message) == (code, message)
    assert o.observations == {"duration_s": result.duration_s, "sdk_ret": sdk_ret}


@pytest.mark.parametrize(
    "yaw_rad, extra",
    [(-1.6, {"closed_loop": True, "turned_deg": 91.7}), (None, {"closed_loop": False, "turned_deg": None})],
    ids=["closed_loop", "fell_back"],
)
def test_move_outcome_with_a_yaw_target(session, yaw_rad, extra):
    session(MoveResult(1.6, 0, 0, yaw_rad=yaw_rad))
    o = motion.move(motion.Velocity(0, 0, -1.0), 2.5, MoveTarget(yaw_rad=-1.57, lead_s=0.2))
    assert o.status == "ok" and o.observations == {"duration_s": 1.6, "sdk_ret": 0, **extra}


@pytest.mark.parametrize(
    "distance_m, extra",
    [(0.9612, {"closed_loop": True, "walked_m": 0.96}), (None, {"closed_loop": False, "walked_m": None})],
    ids=["closed_loop", "fell_back"],
)
def test_move_outcome_with_a_distance_target(session, distance_m, extra):
    session(MoveResult(4.4, 0, 0, distance_m=distance_m))
    o = motion.move(motion.Velocity(0.3, 0, 0), 6.4, MoveTarget(distance_m=1.0, lead_s=1.1))
    assert o.status == "ok" and o.observations == {"duration_s": 4.4, "sdk_ret": 0, **extra}


@pytest.mark.parametrize(
    "error, code, message",
    [
        (Refused("no_lease", "no lease is armed"), "motion_rejected", "no_lease: no lease is armed"),
        (Refused("sdk_exception", "ValueError: x"), "exception", "ValueError: x"),
        (ServiceUnavailable("gone"), "robot_unavailable", "ServiceUnavailable: gone"),
    ],
    ids=["no_lease", "sdk_exception", "unavailable"],
)
def test_refused_primitive_drops_the_connection(session, error, code, message):
    fake, _ = session(error)
    o = motion.single_action("StandDown", 2.0)
    assert (o.status, o.error_code, o.error_message) == ("error", code, message)
    assert fake.dropped


def test_single_action_settles_only_on_success(session):
    _, sleeps = session(3)
    o = motion.single_action("StandDown", 2.0)
    assert (o.error_code, o.error_message, o.observations, sleeps) == (
        "sdk_error",
        "StandDown returned 3",
        {"sdk_ret": 3},
        [],
    )
    _, sleeps = session(0)
    assert motion.single_action("StandDown", 2.0).status == "ok" and sleeps == [2.0]


def test_actions_stop_at_the_first_failing_call(session):
    fake, sleeps = session([0, 1])
    o = motion.actions(("StandUp", "BalanceStand"), 3.0)
    assert (o.error_code, o.error_message, o.observations, sleeps) == (
        "sdk_error",
        "BalanceStand returned 1",
        {"sdk_ret": 1},
        [],
    )
    fake, sleeps = session([5, 0])
    assert motion.actions(("StandUp", "BalanceStand"), 3.0).error_message == "StandUp returned 5"
    assert fake.calls == ["StandUp"]
    fake, sleeps = session([0, 0])
    o = motion.actions(("StandUp", "BalanceStand"), 3.0)
    assert (o.status, fake.calls, sleeps) == ("ok", ["StandUp", "BalanceStand"], [3.0])


def test_injected_error_fails_like_the_first_sdk_call_without_asking(session, monkeypatch):
    fake, sleeps = session(AssertionError("asked the service"))
    monkeypatch.setenv("GO2_STUB_FAULT", "error")
    monkeypatch.setattr(motion.faults, "_faults", motion.faults._SkillFaults())
    o = motion.move(motion.Velocity(0.3, 0, 0), 2.0, MoveTarget(distance_m=1.0, lead_s=1.1))
    assert (o.error_code, o.error_message, o.observations, o.timing) == (
        "sdk_error",
        f"Move returned {STUB_ERR_INJECTED}",
        {"duration_s": 0.0, "sdk_ret": STUB_ERR_INJECTED},
        {},
    )
    monkeypatch.setattr(motion.faults, "_faults", motion.faults._SkillFaults())
    assert motion.actions((), 1.0).status == "ok"  # no calls: nothing to fail, the fault stays unused
    o = motion.actions(("StandUp", "BalanceStand"), 3.0)
    assert (o.error_message, o.observations, o.timing, fake.calls, sleeps) == (
        f"StandUp returned {STUB_ERR_INJECTED}",
        {"sdk_ret": STUB_ERR_INJECTED},
        {},
        [],
        [1.0],
    )
