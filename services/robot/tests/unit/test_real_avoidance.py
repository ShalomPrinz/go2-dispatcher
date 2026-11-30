"""Obstacle avoidance on the real backend with a fake avoid client (services/robot/docs/robot.md#obstacle-avoidance)."""

from __future__ import annotations

import pytest

from services.robot.backends import StartupFailed, real
from services.robot.tests.fake_sport import FakeClient


class FakeAvoid:
    """An avoid client: ``enabled`` is what SwitchGet reads; SwitchSet(True) makes it so unless ``stuck_off``."""

    def __init__(self, enabled=True, stuck_off=False, get_code=0, remote_ret=0):
        self.enabled, self.stuck_off, self.get_code, self.remote_ret = enabled, stuck_off, get_code, remote_ret
        self.calls: list[tuple] = []

    def SwitchGet(self):
        self.calls.append(("SwitchGet",))
        return self.get_code, (self.enabled if self.get_code == 0 else None)

    def SwitchSet(self, on):
        self.calls.append(("SwitchSet", on))
        if not self.stuck_off:
            self.enabled = on
        return 0

    def UseRemoteCommandFromApi(self, on):
        self.calls.append(("UseRemoteCommandFromApi", on))
        return self.remote_ret

    def Move(self, vx, vy, vyaw):
        self.calls.append(("Move", vx, vy, vyaw))
        return 0


def test_avoidance_already_on_is_not_switched():
    avoid, waits = FakeAvoid(enabled=True), []
    real.require_avoidance(avoid, waits.append)
    assert avoid.calls == [("SwitchGet",), ("UseRemoteCommandFromApi", True)] and waits == []


def test_avoidance_off_is_switched_on_waited_for_and_rechecked():
    avoid, waits = FakeAvoid(enabled=False), []
    real.require_avoidance(avoid, waits.append)
    assert [c[0] for c in avoid.calls] == ["SwitchGet", "SwitchSet", "SwitchGet", "UseRemoteCommandFromApi"]
    assert waits == [real.AVOID_SWITCH_WAIT_S]


@pytest.mark.parametrize("avoid", [FakeAvoid(enabled=False, stuck_off=True), FakeAvoid(get_code=3)])
def test_avoidance_not_confirmed_refuses_and_never_takes_the_remote(avoid):
    with pytest.raises(StartupFailed):
        real.require_avoidance(avoid, lambda s: None)
    assert ("UseRemoteCommandFromApi", True) not in avoid.calls


def test_remote_command_failure_refuses():
    with pytest.raises(StartupFailed):
        real.require_avoidance(FakeAvoid(remote_ret=7), lambda s: None)


def test_velocities_go_through_the_avoid_client_and_the_rest_through_sport():
    sport, avoid = FakeClient(), FakeAvoid()
    client = real.AvoidingClient(sport, avoid)
    assert client.Move(0.6, 0.0, 0.0) == 0
    client.StopMove()
    client.StandDown()
    assert avoid.calls == [("Move", 0.6, 0.0, 0.0)]
    assert sport.calls == ["StopMove", "StandDown"]


@pytest.fixture
def backend(monkeypatch):
    sport, avoid = FakeClient(), FakeAvoid(enabled=False)
    monkeypatch.setattr(real, "get_sport_client", lambda: sport)
    monkeypatch.setattr(real, "get_avoid_client", lambda: avoid)
    monkeypatch.setattr(real.dds, "init_dds", lambda: None)
    monkeypatch.setattr(real.time, "sleep", lambda s: None)
    return real.RealBackend(), sport, avoid


def test_motion_opts_in_then_restore_uses_the_same_client(backend):
    robot, _sport, avoid = backend
    client, _wait, _arm = robot.motion(None)  # type: ignore[arg-type]
    assert isinstance(client, real.AvoidingClient) and avoid.enabled
    robot.restore_remote_command()
    assert avoid.calls[-1] == ("UseRemoteCommandFromApi", False)


def test_restore_without_a_service_uses_a_fresh_client(backend):
    robot, _sport, avoid = backend
    robot.restore_remote_command()  # the fallback stop path: no motion() in this process
    assert avoid.calls == [("UseRemoteCommandFromApi", False)]


def test_restore_failure_raises(backend, monkeypatch):
    robot, _sport, avoid = backend
    avoid.remote_ret = 5
    with pytest.raises(RuntimeError):
        robot.restore_remote_command()
