"""FakeClock, FakeExecutor and make_runlog for dispatcher loop tests (tests/docs/testing.md)."""

from __future__ import annotations

import threading
import time
import uuid
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from contract.schema import SCHEMA_VERSION
from dispatcher.config import Config
from dispatcher.llm.client import PlannerClient
from dispatcher.models import (
    ExecOutcome,
    ExecResult,
    ObstacleDistances,
    Posture,
    ProcessRun,
    RobotState,
    SkillError,
    SkillResponse,
    StateReadError,
    StopCause,
    StopMoveResult,
    WatchResult,
)
from dispatcher.registry import SkillDescriptor
from dispatcher.runlog.session import SessionInfo
from dispatcher.runlog.sinks import Observer
from dispatcher.runlog.writer import RunLogFactory

FAKE_CLOCK_START = 1000.0


def make_runlog(cfg: Config, planner: PlannerClient, factory: type[RunLogFactory] = RunLogFactory) -> RunLogFactory:
    """The run log ``app.build_dispatcher`` gives the dispatcher: under ``cfg``, from ``planner``'s surface.
    ``factory`` is a ``RunLogFactory`` subclass, e.g. one whose ``open`` fails."""
    return factory(cfg.run_log_dir, uuid.uuid4().hex, SessionInfo.collect(cfg, planner.surface))


class FakeClock:
    """Manual monotonic clock: ``now()`` only moves on ``advance(seconds)``."""

    def __init__(self, start: float = FAKE_CLOCK_START):
        self._t = start
        self._lock = threading.Lock()

    def now(self) -> float:
        with self._lock:
            return self._t

    def advance(self, seconds: float) -> None:
        with self._lock:
            self._t += seconds


def state(posture: Posture, obstacle_m: ObstacleDistances | None = None) -> RobotState:
    return RobotState(t=time.time(), backend="stub", posture=posture, obstacle_m=obstacle_m)


def exec_result(
    outcome: ExecOutcome = "ok",
    *,
    skill: str = "walk",
    observations: dict | None = None,
    posture: Posture | None = None,
    obstacle_m: ObstacleDistances | None = None,
    error_code: str | None = None,
    error_message: str | None = None,
    interrupt_cause: StopCause | None = None,
    stop_move: StopMoveResult | None = None,
) -> ExecResult:
    """An ``ExecResult``. ``ok``/``error`` carry a response (with ``state_after`` if
    ``posture`` is given); other outcomes carry none."""
    response = None
    if outcome == "ok" or outcome == "error":
        error = None
        if outcome == "error":
            error_code = error_code or "sdk_error"
            error_message = error_message or "Move returned 1"
            error = SkillError(code=error_code, message=error_message)
        response = SkillResponse(
            schema_version=SCHEMA_VERSION,
            skill=skill,
            status=outcome,
            observations=observations or {},
            error=error,
            state_after=state(posture, obstacle_m) if posture else None,
        )
    elif outcome != "ok" and error_code is None:
        error_code, error_message = outcome, error_message or f"step {outcome}"
    return ExecResult(
        outcome=outcome,
        interrupt_cause=interrupt_cause,
        process=ProcessRun(response=response, exit_code=0, pid=12345),
        duration_ms=1.0,
        error_code=error_code,
        error_message=error_message,
        stop_move=stop_move,
    )


def stop_move_result(
    reason: StopCause = StopCause.OPERATOR,
    *,
    ok: bool = True,
    posture: Posture | None = None,
    service_lost: bool = False,
) -> StopMoveResult:
    """A service stop when ``ok`` and the service was not lost, else a fallback (failed unless ``ok``)."""
    after = state(posture) if posture is not None else None
    if ok and not service_lost:
        return StopMoveResult(ok=True, reason=reason, stop_path="service", duration_ms=1.0, state_after=after)
    return StopMoveResult(
        ok=ok,
        reason=reason,
        stop_path="fallback",
        duration_ms=1.0,
        exit_code=0 if ok else 1,
        service_lost=service_lost,
        state_after=after,
    )


class FakeStream:
    """A state stream that writes nothing; records its path, its observers and whether it was closed."""

    def __init__(self, path: Path, observers: Sequence[Observer] = ()):
        self.path = path
        self.observers = tuple(observers)
        self.closed = False

    def close(self) -> None:
        self.closed = True


ScriptItem = ExecResult | BaseException | Callable[[dict], ExecResult]


class FakeExecutor:
    """Executor stand-in returning scripted results, one per ``run()``:

    - an ``ExecResult`` -> returned;
    - an exception instance -> raised;
    - a callable ``f(call_kwargs) -> ExecResult`` -> called (to block, set the stop
      event, advance a clock, ...).

    Records ``runs`` (kwargs dicts incl. ``skill`` and ``params``), ``kills`` (causes)
    and ``stop_moves`` (reasons). ``stop_move`` returns ok unless ``stop_move_ok=False``;
    its ``state_after`` posture is ``stop_move_posture`` (none if ``None``).
    ``on_kill(cause)`` runs on every ``kill_current``. ``watch`` returns the next of ``watches`` (a
    ``WatchResult``), or every class not seen once they run out; ``watched`` records each call's targets.
    ``fresh_state`` returns ``fresh`` (default: standing), or raises ``StateReadError`` if ``fresh_fails`` (the
    robot service is down); ``fresh_reads`` records each read's ``start`` flag and ``streams`` each task's stream.
    """

    def __init__(
        self,
        results: Sequence[ScriptItem] = (),
        *,
        stop_move_ok: bool = True,
        stop_move_posture: Posture | None = None,
        on_kill: Callable[[StopCause], None] | None = None,
        fresh: RobotState | None = None,
        fresh_fails: bool = False,
        watches: Sequence[WatchResult] = (),
    ):
        self.results = list(results)
        self.watches = list(watches)
        self.watched: list[tuple[str, ...]] = []
        self.fresh = fresh
        self.fresh_fails = fresh_fails
        self.fresh_reads: list[bool] = []  # the ``start`` flag of each read
        self.streams: list[FakeStream] = []
        self.stop_move_ok = stop_move_ok
        self.stop_move_posture: Posture | None = stop_move_posture
        self.on_kill = on_kill
        self.runs: list[dict[str, Any]] = []
        self.kills: list[StopCause] = []
        self.stop_moves: list[StopCause] = []
        self.closed = False

    def run(
        self,
        skill: SkillDescriptor,
        params: dict,
        *,
        fault: str | None,
        timeout_s: float,
        remaining_task_s: float,
        stop_event: threading.Event,
        wake_on: Sequence[tuple[str, float | None]] = (),
    ) -> ExecResult:
        call = {
            "skill": skill.name,
            "params": params,
            "fault": fault,
            "timeout_s": timeout_s,
            "remaining_task_s": remaining_task_s,
            "stop_event": stop_event,
            "wake_on": list(wake_on),
        }
        n = len(self.runs)
        self.runs.append(call)
        if n >= len(self.results):
            raise AssertionError(f"FakeExecutor.run called {n + 1} times; only {len(self.results)} results scripted")
        item = self.results[n]
        if isinstance(item, BaseException):
            raise item
        if isinstance(item, ExecResult):
            return item
        return item(call)

    def watch(self, targets: Sequence[str], *, remaining_task_s: float, stop_event: threading.Event) -> WatchResult:
        n = len(self.watched)
        self.watched.append(tuple(targets))
        if n < len(self.watches):
            return self.watches[n]
        return WatchResult(seen=dict.fromkeys(targets), duration_ms=1.0)

    def kill_current(self, cause: StopCause) -> bool:
        self.kills.append(cause)
        if self.on_kill is not None:
            self.on_kill(cause)
        return False

    def stop_move(self, reason: StopCause) -> StopMoveResult:
        self.stop_moves.append(reason)
        return stop_move_result(reason, ok=self.stop_move_ok, posture=self.stop_move_posture)

    def fresh_state(self, *, start: bool = True) -> RobotState:
        self.fresh_reads.append(start)
        if self.fresh_fails:
            raise StateReadError("ServiceUnavailable: no robot service")
        return self.fresh if self.fresh is not None else state("standing")

    def state_stream(self, path: Path, t_start: float, observers: Sequence[Observer] = ()) -> FakeStream:
        stream = FakeStream(path, observers)
        self.streams.append(stream)
        return stream

    def close(self) -> None:
        self.closed = True
