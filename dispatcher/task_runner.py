"""One task from start to end: plan -> validate -> execute -> feed back (dispatcher/docs/loop-and-context.md)."""

from __future__ import annotations

import sys
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import NoReturn

from . import operator_messages, prompts
from .config import Config
from .context import ContextInput, Feedback, build_user_message, schema_retry_message
from .execution import SkillExecutor
from .llm.client import LLMInterrupted, LLMResult, LLMUnavailable, PlannerClient
from .models import (
    KILLED_OUTCOMES,
    Posture,
    RequestReason,
    ReturnReason,
    RobotServiceLostError,
    RobotState,
    StartState,
    StateReadError,
    StepDispatch,
    StepRef,
    StepResult,
    StopCause,
    StopMoveResult,
    TaskOutcome,
    TaskOutcomeCode,
    TaskSummary,
)
from .planning.bounds import cut_message, precheck
from .planning.budget import MotionBudget
from .planning.plan import stop_hits
from .planning.validation import PlanCheck, check_reply
from .planning.verification import verify
from .registry import Registry
from .runlog.events import (
    ExceptionRaised,
    LlmError,
    LlmInterrupted,
    LlmRequest,
    LlmResponse,
    LlmRetry,
    PlanInvalid,
    PlanRecord,
    StepRecord,
    StepStart,
    StopMove,
    TaskEnd,
    TaskEvent,
    TaskStart,
)
from .runlog.format import stream_path
from .runlog.sinks import Observer, publish
from .runlog.writer import RunLog, RunLogFactory
from .stop_gate import StopGate

__all__ = ["TaskRunner"]

EXCEPTION_WHERE = "run_task"
PRECONDITION_ERROR_CODE = "precondition_failed"


def _numeric_usage(usage: dict) -> dict[str, float]:
    return {k: v for k, v in usage.items() if isinstance(v, (int, float)) and not isinstance(v, bool)}


@dataclass(frozen=True)
class _Ending:
    """How a task ended, passed whole to ``TaskRunner._end`` (dispatcher/docs/loop-and-context.md)."""

    outcome: TaskOutcomeCode
    message: str | None = None
    detail: str = ""
    exception_type: str = "Exception"
    stop_move: StopMoveResult | None = None


class _TaskEnded(Exception):
    """Raised inside the loop to end the task; ``run`` handles it once (dispatcher/docs/loop-and-context.md)."""

    def __init__(self, ending: _Ending):
        super().__init__(ending.outcome)
        self.ending = ending


class TaskRunner:
    """Runs one task on the task thread and holds its state; built per task by ``Dispatcher.run_task`` and used
    once. Other threads reach the task only through its ``StopGate``."""

    def __init__(
        self,
        cfg: Config,
        registry: Registry,
        planner: PlannerClient,
        executor: SkillExecutor,
        gate: StopGate,
        *,
        runlog: RunLogFactory,
        clock: Callable[[], float],
        observers: tuple[Observer, ...],
        task: str,
        source: str,
        sender_id: str | None,
        previous: TaskSummary | None,
    ):
        self.cfg = cfg
        self.registry = registry
        self.planner = planner
        self.executor = executor
        self._gate = gate
        self.runlog_factory = runlog
        self.clock = clock
        self.observers = observers

        self.run_id = uuid.uuid4().hex
        self.task = task
        self.source = source
        self.sender_id = sender_id
        self.previous = previous
        self.t_start = clock()
        self.ts_start = datetime.now().astimezone().isoformat()
        self.deadline = self.t_start + cfg.loop.task_time_limit_s
        self.budget = MotionBudget(cfg.motion_budget.max_distance_m, cfg.motion_budget.max_rotation_deg)
        self.log: RunLog | None = None  # set once the file opens (dispatcher/docs/run-log.md)
        self.steps: list[StepResult] = []
        self.dispatched_count = 0
        self.failures = 0
        self.llm_calls = 0
        self.rejections = 0
        self.horizon_rejections = 0
        self.feedback = Feedback()
        self.last_failure: StepResult | None = None
        self.stop_move_failed = False
        self.usage_totals: dict[str, float] = {}
        self.state: RobotState | None = None  # last known state (dispatcher/docs/loop-and-context.md)
        self.origin: RobotState | None = None  # state at the task's start; the model's position is relative to it

    def run(self) -> TaskOutcome:
        """Run the task and return how it ended; any ``Exception`` ends it ``INTERNAL_ERROR``."""
        stream = None
        try:
            start = self._read_start_state()
            self._open_log(start)
            try:
                if start.error is not None:  # no plan without a fresh state (dispatcher/docs/loop-and-context.md)
                    self._state_unavailable(start.error)
                if self.log is not None:
                    stream = self.executor.state_stream(stream_path(self.log.path), self.t_start, self.observers)
                self._loop()
            except _TaskEnded as ended:  # the one place a task ends (dispatcher/docs/loop-and-context.md)
                return self._end(ended.ending)
        except Exception as e:  # noqa: BLE001 - every unhandled error ends the task (dispatcher/docs/loop-and-context.md)
            return self._internal_error(e)
        finally:
            try:
                if stream is not None:
                    stream.close()
            finally:
                self._gate.close()  # before the log closes: another thread may be writing to it
                if self.log is not None:
                    self.log.close()

    # --- task setup -------------------------------------------------------------------------

    def _read_start_state(self) -> StartState:
        """Read the state for the task's first plan through the robot service (dispatcher/docs/loop-and-context.md)."""
        try:
            self.state = self.origin = self.executor.fresh_state()
        except StateReadError as e:
            return StartState(age_ms=None, error=str(e))
        return StartState(age_ms=self.state.age_ms)

    def _open_log(self, start_state: StartState) -> None:
        self.log = self.runlog_factory.open(self.run_id, self.t_start, clock=self.clock)
        self._emit(TaskStart(self.task, self.source, self.sender_id, self.previous, self.posture, start_state))
        pending = self._gate.open(self.log)  # after task_start, so it stays the first record
        if pending is not None:
            self._emit(pending)

    # --- helpers ------------------------------------------------------------------------------

    @property
    def posture(self) -> Posture:
        return self.state.posture if self.state is not None else "unknown"

    def _emit(self, event: TaskEvent) -> None:
        publish(event, self.log, self.observers)

    def _remaining_s(self) -> float:
        return self.deadline - self.clock()

    def _record(self, sr: StepResult, stop: StopMoveResult | None = None) -> None:
        """Append a step, update posture and the StopMove flag, log it (and the StopMove of a killed step)."""
        self.steps.append(sr)
        self._apply_state(sr, stop)
        if sr.is_failure:
            self.failures += 1
            self.last_failure = sr
        if sr.dispatch is None:
            self.rejections += 1
        self._emit(StepRecord(sr, self.budget, self.failures, self.posture))
        if stop is not None:
            self._emit(StopMove(stop))

    def _apply_state(self, sr: StepResult | None, stop: StopMoveResult | None) -> None:
        """Update the last known state and the StopMove flag (dispatcher/docs/loop-and-context.md)."""
        step_state = sr.response.state_after if sr is not None and sr.response is not None else None
        for state in (step_state, stop.state_after if stop else None):
            if state is not None:
                self.state = state  # the step's state_after wins over the stop's
                break
        else:
            if sr is not None and sr.outcome in KILLED_OUTCOMES:
                self.state = None
        if stop is not None and not stop.ok:
            self.stop_move_failed = True

    def _context(self) -> str:
        loop = self.cfg.loop
        return build_user_message(
            ContextInput(
                task=self.task,
                state=self.state,
                origin=self.origin,
                budget=self.budget,
                failures=self.failures,
                max_failures=loop.max_failures,
                llm_calls=self.llm_calls,
                max_llm_calls=loop.max_llm_calls,
                history_k=loop.context_history_k,
                steps=self.steps,
                feedback=self.feedback,
                previous=self.previous,
            ),
            self.registry,
        )

    # --- LLM call ------------------------------------------------------------------------------

    def _call(self, user: str, return_reason: RequestReason, retry_of: ReturnReason | None = None) -> LLMResult:
        """One planner call. Raises ``_TaskEnded`` if the call ended the task
        (interrupted, unavailable, or a stop/deadline that arrived during the call)."""
        call_index = self.llm_calls + 1
        try:
            with self._gate.in_phase("llm_call"):  # a stop_requested record during the call says llm_call
                self._emit(LlmRequest(call_index, return_reason, retry_of, user))
                res = self.planner.plan(
                    user=user,
                    call_index=call_index,
                    remaining_s=lambda: self._remaining_s(),
                    stop_event=self._gate.event,
                    on_infra_retry=lambda retry: self._emit(LlmRetry(retry)),
                )
        except LLMInterrupted as e:
            self._emit(LlmInterrupted(call_index, e.cause))
            self._stop(e.cause)
        except LLMUnavailable as e:
            self._emit(LlmError(call_index, e.detail))
            raise _TaskEnded(_Ending("LLM_ERROR", detail=e.detail)) from None

        self.llm_calls += 1
        for k, v in _numeric_usage(res.usage).items():
            self.usage_totals[k] = self.usage_totals.get(k, 0) + v
        self._emit(LlmResponse(call_index, res))
        self._check_interrupts()
        return res

    def _log_invalid(self, res: LLMResult, check: PlanCheck) -> None:
        if check.rejection_kind == "horizon":
            self.horizon_rejections += 1
        self._emit(PlanInvalid(self.llm_calls, check.tool_input, check, self.cfg.loop.planning_horizon))

    # --- interrupts and end ----------------------------------------------------------------------

    def _check_interrupts(self) -> None:
        if self._gate.event.is_set():
            self._stop(StopCause.OPERATOR)
        if self._remaining_s() <= 0:
            self._stop(StopCause.TASK_TIME_LIMIT)

    def _stop(self, cause: StopCause) -> NoReturn:
        """End the task for an interrupt seen by the loop: send StopMove, then raise."""
        self._gate.set_phase("ending")
        smr = self.executor.stop_move(cause)
        raise _TaskEnded(_Ending(cause.task_outcome, stop_move=smr)) from None

    def _state_unavailable(self, error: str) -> NoReturn:
        """End the task for a failed task-start or pre-step read: the state is unknown, so send StopMove, then
        raise."""
        self._gate.set_phase("ending")
        smr = self.executor.stop_move(StopCause.STATE_UNAVAILABLE)
        raise _TaskEnded(_Ending("STATE_UNAVAILABLE", detail=error, stop_move=smr)) from None

    def _service_lost(self) -> NoReturn:
        """End the task for a robot service found dead before a step: the fallback stop, as after a loss during a
        step (dispatcher/docs/loop-and-context.md)."""
        self._gate.set_phase("ending")
        smr = self.executor.stop_move(StopCause.ROBOT_SERVICE_LOST)
        detail = operator_messages.SERVICE_LOST_STOP_CONFIRMED if smr.ok else operator_messages.SERVICE_LOST_STOP_FAILED
        raise _TaskEnded(_Ending("ROBOT_SERVICE_LOST", detail=detail, stop_move=smr)) from None

    def _end(self, ending: _Ending) -> TaskOutcome:
        self._gate.set_phase("ending")
        outcome, stop_move = ending.outcome, ending.stop_move
        if stop_move is not None:
            self._emit(StopMove(stop_move))
            self._apply_state(None, stop_move)

        loop = self.cfg.loop
        facts = operator_messages.OutcomeFacts(
            run_id=self.run_id,
            time_limit_s=loop.task_time_limit_s,
            max_llm_calls=loop.max_llm_calls,
            failures=self.failures,
            last_failure=self.last_failure,
            message=ending.message,
            detail=ending.detail,
            exception_type=ending.exception_type,
        )
        text = operator_messages.operator_message(outcome, facts, stop_move_failed=self.stop_move_failed)
        duration_ms = (self.clock() - self.t_start) * 1000.0
        result = TaskOutcome(
            run_id=self.run_id,
            task=self.task,
            outcome=outcome,
            message=text,
            steps=list(self.steps),
            llm_calls=self.llm_calls,
            failures=self.failures,
            stop_move_failed=self.stop_move_failed,
            duration_ms=duration_ms,
            final_posture=self.posture,
            log_path=str(self.log.path) if self.log is not None else "",
        )
        try:
            self._emit(TaskEnd(result, self.rejections, self.horizon_rejections, self.usage_totals, self.budget))
        except Exception as e:  # noqa: BLE001 - the index row must still be written (dispatcher/docs/loop-and-context.md)
            print(
                f"go2-dispatcher: failed to write task_end for run {self.run_id}: {type(e).__name__}: {e}",
                file=sys.stderr,
            )
        finally:
            if self.log is not None:  # the index row points at the task's log file
                self.runlog_factory.append_index(
                    self.log.path, result, ts_start=self.ts_start, source=self.source, usage_totals=self.usage_totals
                )
        return result

    def _internal_error(self, e: Exception) -> TaskOutcome:
        """Nothing may escape before task_end and the index row are written (dispatcher/docs/loop-and-context.md)."""
        smr: StopMoveResult | None = None
        try:
            try:
                self._emit(ExceptionRaised(EXCEPTION_WHERE, e))
            except Exception:  # noqa: BLE001
                pass
            try:
                self.executor.kill_current(StopCause.SHUTDOWN)
            except Exception:  # noqa: BLE001
                pass
            smr = self.executor.stop_move(StopCause.INTERNAL_ERROR)  # never raises
        finally:
            # also runs if a BaseException (e.g. KeyboardInterrupt) arrives above; it then propagates
            outcome = self._end(_Ending("INTERNAL_ERROR", stop_move=smr, exception_type=type(e).__name__))
        return outcome

    # --- the loop (dispatcher/docs/loop-and-context.md) --------------------------------------------------------------

    def _loop(self) -> NoReturn:
        """Runs until the task ends by raising ``_TaskEnded``."""
        while True:
            self._check_interrupts()
            feedback = self._execute_plan(self._get_valid_plan())
            if feedback.return_reason == "failure" and self.failures >= self.cfg.loop.max_failures:
                raise _TaskEnded(_Ending("FAILURE_BUDGET_EXHAUSTED"))
            self.feedback = feedback

    def _get_valid_plan(self) -> PlanCheck:
        """The request, then at most one schema retry (dispatcher/docs/llm.md). Returns an accepted check (its
        ``plan`` set), or raises ``_TaskEnded``."""
        request = self._context()
        return_reason: RequestReason = self.feedback.return_reason
        retry_of: ReturnReason | None = None
        while True:
            if self.llm_calls >= self.cfg.loop.max_llm_calls:
                raise _TaskEnded(_Ending("CALL_BUDGET_EXHAUSTED"))
            res = self._call(request, return_reason, retry_of)
            check = check_reply(
                res.tool_calls, cut_off=res.cut_off, horizon=self.cfg.loop.planning_horizon, registry=self.registry
            )
            if check.plan is not None:
                return check
            self._log_invalid(res, check)
            if retry_of is not None:
                raise _TaskEnded(_Ending("LLM_INVALID"))
            request, return_reason, retry_of = (  # rebuilt so the Budget shows the call just made
                schema_retry_message(self._context(), check.errors),
                "schema_retry",
                self.feedback.return_reason,
            )

    def _execute_plan(self, check: PlanCheck) -> Feedback:
        """Run an accepted plan up to ``stop_at``. Returns the feedback for the next call, or raises ``_TaskEnded``."""
        plan, path = check.plan, check.plan_path
        assert plan is not None and path is not None  # both set when the check accepted the reply
        stop_at = plan.replan_after or len(plan.steps)
        watched = self.registry.watched()
        self._emit(PlanRecord(self.llm_calls, plan, stop_at, path, check.coercions, check.dropped, watched))
        if plan.status == "DONE":
            raise _TaskEnded(_Ending("DONE", message=plan.message))
        if plan.status == "ABORT":
            raise _TaskEnded(_Ending("ABORTED", message=plan.message))
        if plan.status == "ASK":  # ends the task like ABORT; the answer is a new task (loop-and-context.md)
            raise _TaskEnded(_Ending("ASKED", message=plan.message))

        pre = precheck(plan, stop_at, self.registry, self.budget, call_index=self.llm_calls)
        if pre.rejection is not None:
            self._record(pre.rejection)
            return Feedback.failure(plan.steps, pre.rejection, self.failures, ran=0)

        for i, step in enumerate(plan.steps[:stop_at], start=1):
            self._check_interrupts()
            ref = StepRef(
                call_index=self.llm_calls,
                plan_step=i,
                skill=step.skill,
                params=pre.filled[i - 1],
                stop_on=list(step.stops().values()),
                wake_on=step.wakes(),
            )
            unmet = self._check_precondition(ref)
            if unmet is not None:
                self._record(unmet)
                return Feedback.failure(plan.steps, unmet, self.failures, ran=i - 1)
            watch = plan.watch_set(i, watched)
            sr = self._run_step(ref, watch.targets)
            if sr.is_failure:  # a failing outcome or a failed verdict (dispatcher/docs/loop-and-context.md)
                return Feedback.failure(plan.steps, sr, self.failures, ran=i)
            hits = stop_hits(watch.stops, sr.watch or {})
            if hits:  # the rest of the plan is dropped (dispatcher/docs/loop-and-context.md)
                return Feedback.watch_hit(sr, hits)
        if stop_at < len(plan.steps):
            return Feedback.checkpoint(plan.steps, stop_at)
        return Feedback.plan_complete()

    def _check_precondition(self, ref: StepRef) -> StepResult | None:
        """Read a fresh state and check the step's ``requires`` on it. Returns the step's failed result if the check
        does not hold, or raises ``_TaskEnded`` if the read fails (dispatcher/docs/loop-and-context.md)."""
        try:
            self.state = self.executor.fresh_state(start=False)  # a step never starts the robot service
        except RobotServiceLostError:
            self.state = None
            self._service_lost()
        except StateReadError as e:
            self.state = None
            self._state_unavailable(str(e))
        requires = self.registry[ref.skill].requires
        if requires is None or self.state.posture in requires.posture:
            return None
        required = " or ".join(requires.posture)
        return StepResult(
            ref=ref,
            outcome="precondition_failed",
            error_code=PRECONDITION_ERROR_CODE,
            error_message=prompts.PRECONDITION_UNMET.format(required=required, posture=self.state.posture),
        )

    def _run_step(self, ref: StepRef, targets: Sequence[str] = ()) -> StepResult:
        """Dispatch the step ``ref`` names, then watch ``targets`` if it ended ok. Returns its recorded result, or
        raises ``_TaskEnded``."""
        desc = self.registry[ref.skill]  # precheck passed, so the skill exists
        params = ref.params
        self.dispatched_count += 1
        dispatch = StepDispatch(
            index=self.dispatched_count,
            timeout_s=desc.policy.timeout_s(params),
            motion_cost=desc.policy.motion_cost(params),
            fault=self.cfg.stub.fault_at(self.dispatched_count),
        )
        self.budget.charge(dispatch.motion_cost)

        with self._gate.in_phase("step"):
            self._emit(StepStart(ref, dispatch))
            ex = self.executor.run(
                desc,
                params,
                fault=dispatch.fault,
                timeout_s=dispatch.timeout_s,
                remaining_task_s=self._remaining_s(),
                stop_event=self._gate.event,
                wake_on=[(e.name, e.within_m) for e in ref.wake_on],
            )

        check = verify(desc.expect, params, ex.response, ok=ex.outcome == "ok")
        watch = None  # only after a step that ended ok and stopped cleanly (dispatcher/docs/loop-and-context.md)
        stopped_ok = ex.stop_move is None or ex.stop_move.ok
        if targets and ex.outcome == "ok" and check.verdict != "failed" and stopped_ok:
            with self._gate.in_phase("step"):
                watch = self.executor.watch(targets, remaining_task_s=self._remaining_s(), stop_event=self._gate.event)
        sr = StepResult(
            ref=ref,
            dispatch=dispatch,
            outcome=ex.outcome,
            error_code=ex.error_code,
            error_message=cut_message(ex.error_message) if ex.error_message else None,
            duration_ms=ex.duration_ms,
            process=ex.process,
            verification=check.verdict,
            faults=check.faults,
            goal_misses=check.misses,
            watch=watch.seen if watch is not None else None,
            watch_ms=watch.duration_ms if watch is not None else None,
            watch_error=watch.error if watch is not None else None,
        )
        self._record(sr, ex.stop_move)

        if sr.outcome == "interrupted":
            assert ex.interrupt_cause is not None  # set iff interrupted (ExecResult)
            raise _TaskEnded(_Ending(ex.interrupt_cause.task_outcome))  # the executor already sent StopMove
        if ex.service_lost:  # every loss ends the task, with no further LLM call (dispatcher/docs/loop-and-context.md)
            confirmed = ex.stop_move is not None and ex.stop_move.ok
            detail = (
                operator_messages.SERVICE_LOST_STOP_CONFIRMED
                if confirmed
                else operator_messages.SERVICE_LOST_STOP_FAILED
            )
            raise _TaskEnded(_Ending("ROBOT_SERVICE_LOST", detail=detail))
        if ex.stop_move is not None and not ex.stop_move.ok:  # no LLM call without a confirmed stop (docs/safety.md)
            raise _TaskEnded(_Ending("STOP_FAILED"))
        return sr
