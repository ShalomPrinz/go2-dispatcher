"""The motion loop (services/robot/docs/service.md#robot-service): the move and action primitives, run one at a time on
one thread, and the closed-loop yaw and distance targets of a move. When motion may start and what stops it is
lease.py's."""

from __future__ import annotations

import math
import queue
import sys
import threading
import time
import traceback
from collections.abc import Callable
from dataclasses import dataclass, field

from contract import wire
from services.robot import protocol
from services.robot.backends import ArmHook, SportClient, Wait
from services.robot.service.lease import Abortable, LeaseControl
from services.robot.state_store import StateStore
from services.sdk.constants import CMD_PERIOD_S

YAW_STOP_MARGIN_RAD = math.radians(
    3.0
)  # a yaw target stops this early, for the coast (tunable, services/robot/docs/robot.md)
DISTANCE_STOP_MARGIN_M = 0.04  # a distance target stops this early, for the coast (tunable, robot.md)
MAX_STATE_AGE_S = 0.3  # a targeted move stops on older state (tunable, services/robot/docs/service.md)


@dataclass(kw_only=True)
class Job(Abortable):
    """One primitive for the motion loop, aborted when its lease ends."""

    run: Callable[[Job], dict]
    done: threading.Event = field(default_factory=threading.Event)
    reply: dict | None = None


class NoState(Exception):
    """No state message with imu_rpy, or one older than MAX_STATE_AGE_S."""


class YawTracker:
    """The yaw change since the first read, from ``imu_rpy[2]`` in the store: per-read deltas wrapped to
    (-pi, pi] and summed, so crossing +-pi counts as the short way round. Raises NoState on a read."""

    def __init__(self, store: StateStore) -> None:
        self._store = store
        self._last = self._yaw()
        self.change = 0.0

    def _yaw(self) -> float:
        reading = self._store.read()
        if reading is None or reading.state.imu_rpy is None:
            raise NoState("no state message with imu_rpy")
        if (reading.state.age_ms or 0.0) > MAX_STATE_AGE_S * 1000.0:
            raise NoState(f"the latest state is {reading.state.age_ms:.0f} ms old")
        return reading.state.imu_rpy[2]

    def update(self) -> float:
        yaw = self._yaw()
        delta = math.remainder(yaw - self._last, math.tau)
        self.change += math.pi if delta == -math.pi else delta
        self._last = yaw
        return self.change


class PositionTracker:
    """The planar distance from the first read, from ``position`` (x, y) in the store; ``change`` is that distance.
    Raises NoState on a read."""

    def __init__(self, store: StateStore) -> None:
        self._store = store
        self._x0, self._y0 = self._xy()
        self.change = 0.0

    def _xy(self) -> tuple[float, float]:
        reading = self._store.read()
        if reading is None or reading.state.position is None:
            raise NoState("no state message with position")
        if (reading.state.age_ms or 0.0) > MAX_STATE_AGE_S * 1000.0:
            raise NoState(f"the latest state is {reading.state.age_ms:.0f} ms old")
        return reading.state.position[0], reading.state.position[1]

    def update(self) -> float:
        x, y = self._xy()
        self.change = math.hypot(x - self._x0, y - self._y0)
        return self.change


class Motion:
    """The motion loop thread over the service's one sport client. ``lease`` is the LeaseControl over the same client:
    it admits a primitive, aborts it and sends every StopMove."""

    def __init__(
        self,
        client: SportClient,
        wait: Wait,
        store: StateStore,
        arm_hook: ArmHook,
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.lease = LeaseControl(client, arm_hook, clock=clock)
        self._client = client
        self._wait = wait
        self._store = store
        self._jobs: queue.Queue[Job] = queue.Queue()

    def start(self) -> None:
        threading.Thread(target=self._loop, name="motion-loop", daemon=True).start()
        self.lease.start()

    def submit(self, conn: wire.Conn, token: object, run: Callable[[Job], dict]) -> Job:
        """Queue a primitive for the lease's connection; raises Refusal without a valid lease."""
        job = Job(run=run)
        with self.lease.admit(conn, token, job):
            self._jobs.put(job)
        return job

    def _loop(self) -> None:
        while True:
            job = self._jobs.get()
            try:
                job.reply = job.run(job)
            except Exception as e:
                traceback.print_exc(file=sys.stderr)
                self.lease.stop_move("sport client raised")
                text = f"{type(e).__name__}: {e}"
                job.reply = protocol.error_message(protocol.ERR_SDK_EXCEPTION, text)
            self.lease.finished(job)
            job.done.set()

    @staticmethod
    def _aborted(job: Job) -> dict:
        return protocol.error_message(protocol.ERR_ABORTED, f"the lease ended: {job.abort_reason}")

    def move(
        self,
        vx: float,
        vy: float,
        vyaw: float,
        duration_s: float,
        target: protocol.MoveTarget | None,
    ) -> Callable[[Job], dict]:
        """The move primitive: Move every CMD_PERIOD_S for ``duration_s``, then StopMove. With ``target``,
        ``duration_s`` is the cap: StopMove once the measured yaw change or planar distance is within its stop
        margin of the goal; without a fresh reading, finish open loop at the commanded rate
        (services/robot/docs/service.md)."""
        period = CMD_PERIOD_S
        cap = max(1, round(duration_s / period))

        def ticks(seconds: float) -> int:
            return round(max(0.0, seconds) / period)

        if target is None:
            goal = rate = margin = 0.0
        elif target.yaw_rad is not None:
            goal, rate, margin = abs(target.yaw_rad), abs(vyaw), YAW_STOP_MARGIN_RAD
        else:
            goal, rate, margin = target.distance_m or 0.0, math.hypot(vx, vy), DISTANCE_STOP_MARGIN_M

        def run(job: Job) -> dict:
            sent, move_ret, limit = 0, 0, cap
            tracker: YawTracker | PositionTracker | None = None
            if target is not None:
                try:
                    tracker = YawTracker(self._store) if target.yaw_rad is not None else PositionTracker(self._store)
                except NoState as e:
                    print(f"robot service: open-loop move, {e}", file=sys.stderr, flush=True)
                    limit = min(cap, max(1, ticks(goal / rate + target.lead_s)))
            while sent < limit:
                with self.lease.live(job) as live:
                    if not live:
                        break
                    ret = self._client.Move(vx, vy, vyaw)
                if ret != 0:
                    move_ret = ret
                    break
                sent += 1
                self._wait(period, job.abort)
                if tracker is None:
                    continue
                try:
                    if abs(tracker.update()) >= goal - margin:
                        break
                except NoState as e:  # finish the rest on time; the robot is already moving
                    print(f"robot service: open-loop move from {tracker.change:.3f}, {e}", file=sys.stderr, flush=True)
                    limit = min(cap, sent + ticks((goal - abs(tracker.change)) / rate))
                    tracker = None
            if job.abort.is_set():
                return self._aborted(job)  # whoever ended the lease sent the StopMove
            stop_ret, _ = self.lease.stop_move("move done" if move_ret == 0 else "Move failed")
            measured = None
            if target is not None:
                key = "yaw_rad" if target.yaw_rad is not None else "distance_m"
                measured = {key: None if tracker is None else round(tracker.change, 4)}
            return protocol.message(
                "move", duration_s=round(sent * period, 3), move_ret=move_ret, stop_ret=stop_ret, measured=measured
            )

        return run

    def action(self, name: str) -> Callable[[Job], dict]:
        """The action primitive: one call that waits for its reply, so it is committed under the lock but sent
        outside it; a stop never waits on the reply, and one that lands during the call gets a trailing StopMove."""

        def run(job: Job) -> dict:
            with self.lease.live(job) as live:
                if not live:
                    return self._aborted(job)
                call = getattr(self._client, name)
            ret = call()
            if job.abort.is_set():
                self.lease.stop_move(f"lease ended during {name}")  # the stop may have reached the robot first
                return self._aborted(job)
            return protocol.message("action", ret=ret)

        return run
