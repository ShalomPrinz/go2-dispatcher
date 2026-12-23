"""The avoidance guard with a fake avoid client (services/robot/docs/robot.md#obstacle-avoidance)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from services.sdk import clients


class FakeAvoid:
    """SwitchGet answers from ``gets`` in turn; the other calls return their code."""

    def __init__(self, *gets: tuple[int, object], switch_ret: int = 0, remote_ret: int = 0) -> None:
        self.gets, self.switch_ret, self.remote_ret = list(gets), switch_ret, remote_ret
        self.calls: list[object] = []

    def SwitchGet(self) -> tuple[int, object]:
        self.calls.append("SwitchGet")
        return self.gets.pop(0)

    def SwitchSet(self, on: bool) -> int:
        self.calls.append(("SwitchSet", on))
        return self.switch_ret

    def UseRemoteCommandFromApi(self, on: bool) -> int:
        self.calls.append(("UseRemoteCommandFromApi", on))
        return self.remote_ret


ON, OFF = (0, True), (0, False)
TAKE_REMOTE = ("UseRemoteCommandFromApi", True)


@pytest.fixture
def waits(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    waits: list[float] = []
    monkeypatch.setattr(clients, "time", SimpleNamespace(sleep=waits.append))  # not time.sleep: other threads use it
    return waits


def test_avoidance_already_on_is_not_switched(waits: list[float]) -> None:
    avoid = FakeAvoid(ON)
    assert clients.require_avoidance(avoid) is None
    assert avoid.calls == ["SwitchGet", TAKE_REMOTE] and waits == []


def test_avoidance_off_is_switched_on_waited_for_and_rechecked(waits: list[float]) -> None:
    avoid = FakeAvoid(OFF, ON)
    assert clients.require_avoidance(avoid) is None
    assert avoid.calls == ["SwitchGet", ("SwitchSet", True), "SwitchGet", TAKE_REMOTE]
    assert waits == [clients.AVOID_SWITCH_WAIT_S]


@pytest.mark.parametrize(
    "avoid, reason",
    [
        (FakeAvoid(OFF, OFF), "not confirmed on"),
        (FakeAvoid((3, None), (3, None)), "not confirmed on"),
        (FakeAvoid(OFF, switch_ret=5), "SwitchSet(True) returned 5"),
    ],
    ids=["stuck_off", "get_fails", "set_fails"],
)
def test_avoidance_not_confirmed_refuses_and_never_takes_the_remote(
    avoid: FakeAvoid, reason: str, waits: list[float]
) -> None:
    assert reason in (clients.require_avoidance(avoid) or "")
    assert TAKE_REMOTE not in avoid.calls


def test_remote_command_failure_refuses(waits: list[float]) -> None:
    assert clients.require_avoidance(FakeAvoid(ON, remote_ret=7)) == "UseRemoteCommandFromApi(True) returned 7"
