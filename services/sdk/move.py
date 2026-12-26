"""When a move is over (services/robot/docs/service.md#robot-service): at its measured yaw or distance target, at its
time cap, or on time when no fresh reading is available. The caller sends every Move and StopMove itself. Standard
library only."""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from typing import NamedTuple

from services.sdk.constants import CMD_PERIOD_S
from services.sdk.target import MoveTarget

# a yaw target stops this early, for the coast (tunable, services/robot/docs/robot.md)
YAW_STOP_MARGIN_RAD = math.radians(3.0)
DISTANCE_STOP_MARGIN_M = 0.04  # a distance target stops this early, for the coast (tunable, robot.md)
MAX_STATE_AGE_S = 0.3  # a targeted move stops on older state (tunable, services/robot/docs/service.md)


class Pose(NamedTuple):
    """The state fields a target is measured on, from the latest rt/sportmodestate message, and its age."""

    position: Sequence[float] | None
    imu_rpy: Sequence[float] | None
    age_ms: float | None


ReadPose = Callable[[], "Pose | None"]  # None before the first message


class NoReading(Exception):
    """No state message with the target's field, or one older than MAX_STATE_AGE_S."""


def _fresh(read: ReadPose, field: str) -> Sequence[float]:
    pose = read()
    value = None if pose is None else getattr(pose, field)
    if pose is None or value is None:
        raise NoReading(f"no state message with {field}")
    if (pose.age_ms or 0.0) > MAX_STATE_AGE_S * 1000.0:
        raise NoReading(f"the latest state is {pose.age_ms:.0f} ms old")
    return value


class YawTracker:
    """The yaw change since the first read, from ``imu_rpy[2]``: per-read deltas wrapped to (-pi, pi] and summed, so
    crossing +-pi counts as the short way round. Raises NoReading on a read."""

    def __init__(self, read: ReadPose) -> None:
        self._read = read
        self._last = self._yaw()
        self.change = 0.0

    def _yaw(self) -> float:
        return _fresh(self._read, "imu_rpy")[2]

    def update(self) -> float:
        yaw = self._yaw()
        delta = math.remainder(yaw - self._last, math.tau)
        self.change += math.pi if delta == -math.pi else delta
        self._last = yaw
        return self.change


class PositionTracker:
    """The planar distance from the first read, from ``position`` (x, y); ``change`` is that distance. Raises
    NoReading on a read."""

    def __init__(self, read: ReadPose) -> None:
        self._read = read
        self._x0, self._y0 = self._xy()
        self.change = 0.0

    def _xy(self) -> tuple[float, float]:
        position = _fresh(self._read, "position")
        return position[0], position[1]

    def update(self) -> float:
        x, y = self._xy()
        self.change = math.hypot(x - self._x0, y - self._y0)
        return self.change


class MoveEnd:
    """When a move at (``vx``, ``vy``, ``vyaw``) for ``duration_s`` is over. Build it just before the first Move (it
    takes the first reading) and ask ``reached()`` once after each command period; the first period always runs. With
    ``target``, ``duration_s`` is the cap: the move is over once the measured yaw change or planar distance is within
    its stop margin of the goal; without a fresh reading it finishes open loop at the commanded rate, which
    ``on_open_loop`` gets as a line of text."""

    def __init__(
        self,
        vx: float,
        vy: float,
        vyaw: float,
        duration_s: float,
        target: MoveTarget | None,
        read: ReadPose,
        on_open_loop: Callable[[str], None],
    ) -> None:
        self._on_open_loop = on_open_loop
        self._sent = 0
        self._cap = self._limit = max(1, round(duration_s / CMD_PERIOD_S))
        self._tracker: YawTracker | PositionTracker | None = None
        if target is None:
            return
        if target.yaw_rad is not None:
            self._goal, self._rate, self._margin = abs(target.yaw_rad), abs(vyaw), YAW_STOP_MARGIN_RAD
        else:
            self._goal, self._rate, self._margin = target.distance_m or 0.0, math.hypot(vx, vy), DISTANCE_STOP_MARGIN_M
        try:
            self._tracker = YawTracker(read) if target.yaw_rad is not None else PositionTracker(read)
        except NoReading as e:
            on_open_loop(f"open-loop move, {e}")
            self._limit = min(self._cap, max(1, _periods(self._goal / self._rate + target.lead_s)))

    @property
    def commanded_s(self) -> float:
        """Seconds of motion commanded so far: the command periods counted by ``reached()``."""
        return round(self._sent * CMD_PERIOD_S, 3)

    @property
    def change(self) -> float | None:
        """The measured change at the last reading; None without a target or after a fallback to open loop."""
        return None if self._tracker is None else self._tracker.change

    def reached(self) -> bool:
        """Count one command period that has passed; True once the move is over."""
        self._sent += 1
        if self._tracker is not None:
            try:
                if abs(self._tracker.update()) >= self._goal - self._margin:
                    return True
            except NoReading as e:  # finish the rest on time; the robot is already moving
                change = self._tracker.change
                self._on_open_loop(f"open-loop move from {change:.3f}, {e}")
                self._limit = min(self._cap, self._sent + _periods((self._goal - abs(change)) / self._rate))
                self._tracker = None
        return self._sent >= self._limit


def _periods(seconds: float) -> int:
    return round(max(0.0, seconds) / CMD_PERIOD_S)
