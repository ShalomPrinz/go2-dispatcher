"""The motion loop (services/robot/docs/service.md#robot-service): the move and action primitives, run one at a time on
one thread. When a move is over is services.sdk.move's; when motion may start and what stops it is lease.py's."""

from __future__ import annotations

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
from services.sdk.move import MoveEnd, Pose
from services.sdk.target import MoveTarget


@dataclass(kw_only=True)
class Job(Abortable):
    """One primitive for the motion loop, aborted when its lease ends."""

    run: Callable[[Job], dict]
    done: threading.Event = field(default_factory=threading.Event)
    reply: dict | None = None


def _log(text: str) -> None:
    print(f"robot service: {text}", file=sys.stderr, flush=True)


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
        target: MoveTarget | None,
    ) -> Callable[[Job], dict]:
        """The move primitive: Move every CMD_PERIOD_S for ``duration_s``, then StopMove. With ``target``,
        ``duration_s`` is the cap: StopMove once the measured target is reached (services/sdk/move.py,
        services/robot/docs/service.md)."""

        def run(job: Job) -> dict:
            move_ret = 0
            end = MoveEnd(vx, vy, vyaw, duration_s, target, self._pose, _log)
            while True:
                with self.lease.live(job) as live:
                    if not live:
                        break
                    ret = self._client.Move(vx, vy, vyaw)
                if ret != 0:
                    move_ret = ret
                    break
                self._wait(CMD_PERIOD_S, job.abort)
                if end.reached():
                    break
            if job.abort.is_set():
                return self._aborted(job)  # whoever ended the lease sent the StopMove
            stop_ret, _ = self.lease.stop_move("move done" if move_ret == 0 else "Move failed")
            measured = None
            if target is not None:
                key = "yaw_rad" if target.yaw_rad is not None else "distance_m"
                measured = {key: None if end.change is None else round(end.change, 4)}
            return protocol.message(
                "move",
                duration_s=end.commanded_s,
                move_ret=move_ret,
                stop_ret=stop_ret,
                measured=measured,
            )

        return run

    def _pose(self) -> Pose | None:
        reading = self._store.read()
        if reading is None:
            return None
        return Pose(reading.state.position, reading.state.imu_rpy, reading.state.age_ms)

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
