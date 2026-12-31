"""The dispatcher: one task at a time, stop and shutdown (dispatcher/docs/loop-and-context.md)."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Sequence
from typing import Literal

from .config import Config
from .execution import SkillExecutor
from .llm.client import PlannerClient
from .models import BusyError, StopCause, StopMoveResult, TaskOutcome, TaskSummary
from .registry import Registry
from .runlog.events import StopMove
from .runlog.sinks import Observer, publish
from .runlog.writer import RunLogFactory
from .stop_gate import StopGate
from .task_runner import TaskRunner

__all__ = ["Dispatcher"]


class Dispatcher:
    def __init__(
        self,
        cfg: Config,
        registry: Registry,
        planner: PlannerClient,
        executor: SkillExecutor,
        *,
        runlog: RunLogFactory,
        clock: Callable[[], float] = time.monotonic,
        observers: Sequence[Observer] = (),
    ):
        self.cfg = cfg
        self.registry = registry
        self.planner = planner
        self.executor = executor
        self.runlog_factory = runlog  # built from this planner's surface by the caller (dispatcher/docs/run-log.md)
        self.clock = clock
        self._observers = tuple(observers)  # see every event, e.g. the CLI console trace (dispatcher/docs/run-log.md)
        self.previous: TaskSummary | None = None

        self._task_lock = threading.Lock()
        self._gate: StopGate | None = None  # the running task's; None while idle
        self._robot_stop_lock = threading.Lock()  # held while stop_robot sends

    def is_busy(self) -> bool:
        return self._task_lock.locked()

    def run_task(self, task: str, *, source: str, sender_id: str | None = None) -> TaskOutcome:
        if not task.strip():
            raise ValueError("empty task")
        if not self._task_lock.acquire(blocking=False):
            raise BusyError("a task is running")
        try:
            self._gate = StopGate()  # a stop from here on is honoured (dispatcher/docs/loop-and-context.md)
            outcome = TaskRunner(
                self.cfg,
                self.registry,
                self.planner,
                self.executor,
                self._gate,
                runlog=self.runlog_factory,
                clock=self.clock,
                observers=self._observers,
                task=task,
                source=source,
                sender_id=sender_id,
                previous=self.previous,
            ).run()
            steps = outcome.dispatched_steps
            self.previous = TaskSummary(
                task=task, outcome=outcome.outcome, message=outcome.message, last_step=steps[-1] if steps else None
            )
            return outcome
        finally:
            self._gate = None
            self._task_lock.release()

    def request_stop(self, source: str) -> Literal["stopping", "idle"]:
        gate = self._gate
        requested = gate.request(source) if gate is not None else None
        if requested is None:
            return "idle"
        self.executor.kill_current(StopCause.OPERATOR)
        record, written = requested
        if written:  # the observers run after the kill and outside the gate's lock (dispatcher/docs/run-log.md)
            publish(record, None, self._observers)
        return "stopping"

    def stop_robot(self) -> StopMoveResult | None:
        """StopMove for an operator stop that ``request_stop`` found no task for (docs/safety.md#stop-with-no-task).
        Blocks for the whole stop path, never raises; ``None`` if another call is already sending one."""
        if not self._robot_stop_lock.acquire(blocking=False):
            return None
        try:
            return self.executor.stop_move(StopCause.OPERATOR)
        finally:
            self._robot_stop_lock.release()

    def shutdown(self, wait_s: float) -> None:
        """End a running task, then close the executor (the vision and robot services); safe to call twice."""
        try:
            self._end_running_task(wait_s)
        finally:
            self.executor.close()

    def _end_running_task(self, wait_s: float) -> None:
        if not self.is_busy():
            return
        self.request_stop("shutdown")
        acquired = self._task_lock.acquire(timeout=wait_s) if wait_s > 0 else self._task_lock.acquire(blocking=False)
        if acquired:
            self._task_lock.release()
            return
        self.executor.kill_current(StopCause.SHUTDOWN)
        record = StopMove(self.executor.stop_move(StopCause.SHUTDOWN))
        gate = self._gate
        if gate is not None and gate.write(record):
            publish(record, None, self._observers)
