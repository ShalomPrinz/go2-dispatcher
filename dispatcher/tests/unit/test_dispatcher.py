"""Dispatcher loop tests with ScriptedPlanner + FakeExecutor + FakeClock (tests/docs/testing.md)."""

from __future__ import annotations

import json
import threading
import time
from dataclasses import replace
from pathlib import Path

import pytest

from dispatcher import operator_messages, prompts
from dispatcher.context import build_prompt_surface
from dispatcher.dispatcher import Dispatcher
from dispatcher.llm.client import InfraRetry, LLMInterrupted, LLMUnavailable
from dispatcher.models import (
    BusyError,
    ExecOutcome,
    ObstacleDistances,
    Posture,
    RobotState,
    Sighting,
    SkillError,
    StopCause,
    StopOn,
    ToolCall,
    WatchResult,
)
from dispatcher.planning.plan import Plan, PlanStep
from dispatcher.registry import Registry
from dispatcher.runlog.events import TaskEnd
from dispatcher.runlog.writer import RunLog, RunLogFactory
from dispatcher.tests.helpers import (
    BUILTIN_SKILLS_DIR,
    FakeClock,
    FakeExecutor,
    ScriptedPlanner,
    exec_result,
    make_config,
    make_runlog,
    stop_move_result,
)
from dispatcher.tests.helpers.fakes import state

WAIT_S = 5.0


@pytest.fixture(scope="module")
def registry():
    return Registry.load(BUILTIN_SKILLS_DIR)


def walk(d=0.5, direction="forward"):
    return PlanStep(skill="walk", params={"direction": direction, "distance_m": d})


def turn(a=90, direction="left"):
    return PlanStep(skill="turn", params={"direction": direction, "angle_deg": a})


def detect(target="chair"):
    return PlanStep(skill="detect_object", params={"target": target})


def plan(*steps, replan_after=None):
    return Plan(status="PLAN", steps=list(steps), replan_after=replan_after)


def done(message="all done"):
    return Plan(status="DONE", message=message)


class Rig:
    def __init__(
        self,
        tmp_path,
        registry,
        items,
        results=(),
        *,
        on_call=None,
        executor=None,
        posture: Posture = "standing",
        runlog: type[RunLogFactory] = RunLogFactory,
        **cfg,
    ):
        self.cfg = make_config(tmp_path, **cfg)
        surface = build_prompt_surface(registry, self.cfg.loop.planning_horizon)
        self.planner = ScriptedPlanner(items, surface, on_call=on_call)
        self.executor = executor or FakeExecutor(results, fresh=state(posture))
        self.clock = FakeClock()
        self.d = Dispatcher(
            self.cfg,
            registry,
            self.planner,
            self.executor,
            runlog=make_runlog(self.cfg, self.planner, runlog),
            clock=self.clock.now,
        )

    def run(self, task="do the thing"):
        return self.d.run_task(task, source="test")

    def user(self, n):
        return self.planner.calls[n]["user"]


def records(outcome, type_=None):
    with open(outcome.log_path, encoding="utf-8") as f:
        recs = [json.loads(line) for line in f]
    return [r for r in recs if type_ is None or r["type"] == type_]


def reasons(outcome):
    return [r["return_reason"] for r in records(outcome, "llm_request")]


def test_plan_then_done(tmp_path, registry):
    r = Rig(tmp_path, registry, [plan(walk(), turn(), detect()), done()], [exec_result()] * 3)
    o = r.run()
    assert o.outcome == "DONE"
    assert [s.dispatch.index if s.dispatch else None for s in o.steps] == [1, 2, 3]
    assert o.llm_calls == 2
    assert reasons(o) == ["initial", "plan_complete"]
    assert prompts.NOTICES["plan_complete"] in r.user(1)


def test_skill_calls_run_as_a_plan_and_the_plan_record_says_how(tmp_path, registry):
    reply = [ToolCall(name="turn", input={"direction": "left", "angle_deg": "90"})]
    r = Rig(tmp_path, registry, [reply, done()], [exec_result()])
    o = r.run()
    assert o.outcome == "DONE" and o.steps[0].ref.params == {"direction": "left", "angle_deg": 90}
    first = records(o, "plan")[0]
    assert (first["plan_path"], first["dropped"]) == ("skill_calls", [])
    assert first["coercions"] == [{"step": 1, "skill": "turn", "param": "angle_deg", "raw": "90", "value": 90}]


def test_immediate_done(tmp_path, registry):
    r = Rig(tmp_path, registry, [done("nothing to do")])
    o = r.run()
    assert (o.outcome, o.message, o.steps, r.executor.runs) == ("DONE", "nothing to do", [], [])


def test_abort_with_reason(tmp_path, registry):
    r = Rig(tmp_path, registry, [Plan(status="ABORT", message="I cannot fly.")])
    o = r.run()
    assert (o.outcome, o.message) == ("ABORTED", "I cannot fly.")


def test_ask_ends_the_task_and_the_next_task_sees_the_question(tmp_path, registry):
    ask = Plan(status="ASK", message="Which chair?")
    r = Rig(tmp_path, registry, [plan(turn(), replan_after=1), ask, done()], [exec_result()])
    o = r.run("go to the chair")
    assert (o.outcome, o.message) == ("ASKED", "Question: Which chair?")
    assert (len(o.dispatched_steps), o.llm_calls, r.executor.stop_moves) == (1, 2, [])  # ends as ABORT does
    assert records(o, "plan")[-1]["plan"]["status"] == "ASK"
    assert records(o, "task_end")[0]["outcome"] == "ASKED"
    assert r.run("the left one").outcome == "DONE"
    previous = "## Previous task\nTask: go to the chair\nOutcome: ASKED\nMessage: Question: Which chair?\n"
    assert r.user(2).startswith(previous)


def test_checkpoint(tmp_path, registry):
    r = Rig(
        tmp_path, registry, [plan(walk(), turn(), detect(), replan_after=1), plan(turn()), done()], [exec_result()] * 2
    )
    o = r.run()
    assert o.outcome == "DONE"
    user = r.user(1)
    assert "2. turn(direction=left, angle_deg=90) [pending]" in user
    assert "3. detect_object(target=chair) [pending]" in user
    assert reasons(o)[1] == "checkpoint"
    assert o.failures == 0


def test_failure_abandons_rest(tmp_path, registry):
    r = Rig(
        tmp_path,
        registry,
        [plan(walk(), turn(), detect()), done()],
        [exec_result(), exec_result("error", skill="turn")],
    )
    o = r.run()
    assert len(r.executor.runs) == 2
    assert o.failures == 1
    user = r.user(1)
    assert "3. detect_object(target=chair) [abandoned]" in user
    assert "failure 1 of 3" in user
    assert reasons(o)[1] == "failure"


def test_failure_budget(tmp_path, registry):
    r = Rig(tmp_path, registry, [plan(walk())] * 3, [exec_result("error")] * 3, loop={"max_failures": 3})
    o = r.run()
    assert o.outcome == "FAILURE_BUDGET_EXHAUSTED"
    assert len(r.planner.calls) == 3
    assert o.failures == 3


def test_failed_verdict_abandons_rest_and_replans(tmp_path, registry):
    """An ok step whose goal check failed is a failure: the model sees the verdict and the observed state."""
    sit = PlanStep(skill="sit", params={})
    results = [exec_result(skill="sit", posture="standing")]  # sit expects sitting
    r = Rig(tmp_path, registry, [plan(sit, walk()), done()], results)
    o = r.run()
    assert o.outcome == "DONE" and len(r.executor.runs) == 1
    assert [(s.outcome, s.verification) for s in o.steps] == [("ok", "failed")]
    assert (o.failures, reasons(o)) == (1, ["initial", "failure"])
    assert records(o, "task_end")[0]["rejections"] == 0
    user = r.user(1)
    assert "Posture: standing" in user
    assert "1. sit() -> ok; verification failed: the step did not reach its goal" in user
    assert "2. walk(direction=forward, distance_m=0.5) [abandoned]" in user
    assert "failed at step 1 (sit): verification failed. This is failure 1 of 3." in user


def test_failed_walk_records_and_shows_the_distance_moved(tmp_path, registry):
    moved = exec_result(posture="standing")
    assert moved.process is not None and moved.response is not None
    at = [RobotState(t=0.0, backend="stub", posture="standing", position=[x, 0.0, 0.3]) for x in (0.0, 0.42)]
    sampled = {"state_before": at[0], "state_after": at[1]}
    process = moved.process.model_copy(update={"response": replace(moved.response, **sampled)})
    moved = moved.model_copy(update={"process": process})
    r = Rig(tmp_path, registry, [plan(walk(1.0)), done()], [moved])
    o = r.run()
    assert [(s.outcome, s.verification) for s in o.steps] == [("ok", "failed")]
    [rec] = records(o, "step_result")
    assert rec["goal_misses"] == [{"key": "position_delta", "measured": pytest.approx(0.42), "expected": 1.0}]
    assert "1. walk(direction=forward, distance_m=1) -> ok; verification failed: moved 0.42 m of 1.00 m" in r.user(1)


def test_failed_verdicts_exhaust_the_failure_budget(tmp_path, registry):
    sit = PlanStep(skill="sit", params={})
    results = [exec_result(skill="sit", posture="standing")] * 2
    r = Rig(tmp_path, registry, [plan(sit)] * 2, results, loop={"max_failures": 2})
    o = r.run()
    assert (o.outcome, o.failures, len(r.planner.calls)) == ("FAILURE_BUDGET_EXHAUSTED", 2, 2)
    assert o.message.endswith("Last failure: sit: verification failed: the step did not reach its goal")


def test_failed_step_gets_no_verdict_and_shows_only_a_detected_fault(tmp_path, registry):
    sit = PlanStep(skill="sit", params={})
    results = [
        exec_result("error", skill="sit", posture="standing"),  # sdk_error: command_rejected; sit's goal not met
        exec_result("error", skill="sit", posture="standing", error_code="exception", error_message="boom"),
    ]
    r = Rig(tmp_path, registry, [plan(sit), plan(sit)], results, loop={"max_failures": 2})
    o = r.run()
    assert [(s.verification, s.faults) for s in o.steps] == [(None, ["command_rejected"]), (None, [])]
    assert "1. sit() -> error: Move returned 1; the robot rejected the command\n" in r.user(1)
    assert "failed at step 1 (sit): error." in r.user(1)
    assert (o.outcome, o.failures) == ("FAILURE_BUDGET_EXHAUSTED", 2)
    assert o.message.endswith("Last failure: sit: boom")


def test_unverified_and_unavailable_verdicts_do_not_escalate(tmp_path, registry):
    no_expect = Registry({n: registry[n] for n in registry.names()} | {"walk": replace(registry["walk"], expect=None)})
    results = [exec_result(posture="standing"), exec_result(skill="turn", posture="standing")]  # turn: no yaw sample
    r = Rig(tmp_path, no_expect, [plan(walk(), turn()), done()], results)
    o = r.run()
    assert [s.verification for s in o.steps] == ["unverified", "unavailable"]
    assert (o.outcome, o.failures, reasons(o)) == ("DONE", 0, ["initial", "plan_complete"])


def test_checkpoints_never_count(tmp_path, registry):
    items = [plan(walk(0.2), walk(0.2), replan_after=1)] * 5 + [done()]
    r = Rig(tmp_path, registry, items, [exec_result()] * 5, loop={"max_failures": 1})
    o = r.run()
    assert o.outcome == "DONE"
    assert o.failures == 0


def test_call_budget(tmp_path, registry):
    r = Rig(tmp_path, registry, [plan(walk(0.2))] * 4, [exec_result()] * 4, loop={"max_llm_calls": 4})
    o = r.run()
    assert o.outcome == "CALL_BUDGET_EXHAUSTED"
    assert len(r.planner.calls) == 4 and o.llm_calls == 4


def test_schema_retry_success(tmp_path, registry):
    bad = {"status": "PLAN", "steps": []}
    r = Rig(tmp_path, registry, [bad, plan(walk()), done()], [exec_result()])
    o = r.run()
    assert o.outcome == "DONE"
    assert o.llm_calls == 3
    assert o.failures == 0
    retry = records(o, "llm_request")[1]
    assert (retry["return_reason"], retry["retry_of"]) == ("schema_retry", "initial")
    first, rebuilt = r.user(0), r.user(1)
    assert "Model calls: 0 of " in first and "Model calls: 1 of " in rebuilt
    assert rebuilt.startswith(
        first.replace("Model calls: 0 of ", "Model calls: 1 of ") + "\n\n" + prompts.REJECTION_HEADER
    )
    assert len(records(o, "plan_invalid")) == 1


def test_schema_retry_failure(tmp_path, registry):
    bad = {"status": "PLAN", "steps": []}
    r = Rig(tmp_path, registry, [bad, bad])
    o = r.run()
    assert o.outcome == "LLM_INVALID"
    assert o.llm_calls == 2


def test_horizon_rejection(tmp_path, registry):
    too_long = {"status": "PLAN", "steps": [walk().model_dump()] * 3}
    r = Rig(tmp_path, registry, [too_long, plan(turn()), done()], [exec_result()], loop={"planning_horizon": 2})
    o = r.run()
    assert o.outcome == "DONE"
    (hr,) = records(o, "plan_invalid")
    assert (hr["rejection_kind"], hr["steps_in_plan"], hr["horizon"]) == ("horizon", 3, 2)
    assert [c["skill"] for c in r.executor.runs] == ["turn"]
    assert records(o, "task_end")[0]["horizon_rejections"] == 1


def test_bounds_rejection(tmp_path, registry):
    r = Rig(tmp_path, registry, [plan(walk(), turn(), walk(99)), done()])
    o = r.run()
    assert r.executor.runs == []
    assert o.failures == 1
    assert o.steps[0].outcome == "rejected" and o.steps[0].ref.plan_step == 3
    user = r.user(1)
    for line in (
        "1. walk(direction=forward, distance_m=0.5) [abandoned]",
        "2. turn(direction=left, angle_deg=90) [abandoned]",
        "3. walk(direction=forward, distance_m=99) [abandoned]",
    ):
        assert line in user
    assert "- rejected before running: walk(" in user


def test_motion_budget_rejection(tmp_path, registry):
    r = Rig(tmp_path, registry, [plan(walk(1.5), walk(1.0)), done()], motion_budget={"max_distance_m": 2})
    o = r.run()
    assert r.executor.runs == []
    rej = o.steps[0]
    assert (rej.outcome, rej.ref.plan_step) == ("motion_budget_exceeded", 2)
    assert rej.error_message is not None
    assert "travel" in rej.error_message and "0.5" in rej.error_message
    assert o.failures == 1


def test_unmet_precondition_fails_the_step_without_running_it_and_replans(tmp_path, registry):
    r = Rig(tmp_path, registry, [plan(detect(), walk(), turn()), done()], [exec_result()], posture="sitting")
    o = r.run()
    assert o.outcome == "DONE"
    assert [c["skill"] for c in r.executor.runs] == ["detect_object"] and r.executor.stop_moves == []
    assert (o.failures, reasons(o)) == (1, ["initial", "failure"])
    rec = records(o, "step_result")[1]
    assert (rec["outcome"], rec["error_code"]) == ("precondition_failed", "precondition_failed")
    assert (rec["ref"]["plan_step"], rec["dispatch"], rec["posture"]) == (2, None, "sitting")
    assert rec["budget_used"]["distance_m"] == 0 and records(o, "task_end")[0]["rejections"] == 1
    user = r.user(1)
    for line in (
        "- rejected before running: walk(direction=forward, distance_m=0.5) -> precondition_failed: "
        "this step needs the robot to be standing, but its posture is sitting",
        "2. walk(direction=forward, distance_m=0.5) [abandoned]",
        "3. turn(direction=left, angle_deg=90) [abandoned]",
    ):
        assert line in user
    assert "1. detect_object(target=chair) [abandoned]" not in user
    assert "failed at step 2 (walk): precondition_failed. This is failure 1 of 3." in user


def test_unmet_preconditions_exhaust_the_failure_budget(tmp_path, registry):
    r = Rig(tmp_path, registry, [plan(walk())] * 2, posture="sitting", loop={"max_failures": 2})
    o = r.run()
    assert o.outcome == "FAILURE_BUDGET_EXHAUSTED" and len(r.planner.calls) == 2 and r.executor.runs == []
    assert o.message.endswith("walk: this step needs the robot to be standing, but its posture is sitting")


def test_budget_charged_on_error(tmp_path, registry):
    r = Rig(tmp_path, registry, [plan(walk(1.5)), done()], [exec_result("error")])
    o = r.run()
    assert "Travel: 1.5 of 10 m used" in r.user(1)
    assert records(o, "step_result")[0]["budget_used"]["distance_m"] == 1.5


def test_llm_unavailable(tmp_path, registry):
    r = Rig(tmp_path, registry, [LLMUnavailable("APIStatusError 500")])
    o = r.run()
    assert o.outcome == "LLM_ERROR"
    assert "APIStatusError 500" in o.message
    assert len(records(o, "llm_error")) == 1


def test_llm_interrupted_operator(tmp_path, registry):
    r = Rig(tmp_path, registry, [LLMInterrupted(StopCause.OPERATOR)])
    o = r.run()
    assert o.outcome == "STOPPED"
    assert r.executor.stop_moves == ["operator"]
    assert len(records(o, "llm_interrupted")) == 1


def test_task_end_written_once(tmp_path, registry):
    for i, (item, outcome) in enumerate(
        [(LLMInterrupted(StopCause.OPERATOR), "STOPPED"), (LLMUnavailable("APIStatusError 500"), "LLM_ERROR")]
    ):
        r = Rig(tmp_path / str(i), registry, [item])
        o = r.run()
        assert o.outcome == outcome
        (end,) = records(o, "task_end")
        assert end["outcome"] == outcome


def test_stop_during_step(tmp_path, registry):
    res = exec_result(
        "interrupted",
        interrupt_cause=StopCause.OPERATOR,
        stop_move=stop_move_result(StopCause.OPERATOR, posture="standing"),
    )
    r = Rig(tmp_path, registry, [plan(walk(), turn())], [res])
    o = r.run()
    assert o.outcome == "STOPPED"
    assert o.failures == 0  # interrupted is not a failure
    assert len(r.planner.calls) == 1
    assert r.executor.stop_moves == []
    sm = records(o, "stop_move")
    assert len(sm) == 1 and sm[0]["ok"] is True and sm[0]["reason"] == "operator"
    types = [rec["type"] for rec in records(o)]
    assert types[types.index("step_result") + 1] == "stop_move"
    assert "stop_move" not in records(o, "step_result")[0]


def test_stop_between_steps(tmp_path, registry):
    def step1(call):
        call["stop_event"].set()
        return exec_result()

    r = Rig(tmp_path, registry, [plan(walk(), turn())], [step1])
    o = r.run()
    assert o.outcome == "STOPPED"
    assert len(r.executor.runs) == 1
    assert r.executor.stop_moves == ["operator"]


def test_stop_during_llm_call_skips_retry(tmp_path, registry):
    planner_ref = {}

    def on_call(call_index):
        planner_ref["p"].calls[-1]["stop_event"].set()

    r = Rig(tmp_path, registry, [{"status": "PLAN", "steps": []}, done()], on_call=on_call)
    planner_ref["p"] = r.planner
    o = r.run()
    assert o.outcome == "STOPPED"
    assert len(r.planner.calls) == 1
    assert r.executor.stop_moves == ["operator"]


def test_stop_requested_during_names_the_phase(tmp_path, registry):
    def stop(r):
        assert r.d.request_stop("test") == "stopping"

    def step(call):
        stop(r)
        return exec_result()

    class StopBeforeStep(FakeExecutor):
        def fresh_state(self, *, start=True):
            if not start:  # the pre-step read runs between the plan and the step
                stop(r)
            return super().fresh_state(start=start)

    cases = {
        "llm_call": dict(items=[done()], on_call=lambda _: stop(r)),
        "step": dict(items=[plan(walk())], results=[step]),
        "between": dict(items=[plan(walk())], executor=StopBeforeStep([exec_result()])),
    }
    for during, kw in cases.items():
        r = Rig(tmp_path / during, registry, **kw)
        o = r.run()
        assert o.outcome == "STOPPED"
        assert [rec["during"] for rec in records(o, "stop_requested")] == [during]


def test_request_stop_idle(tmp_path, registry):
    r = Rig(tmp_path, registry, [])
    assert r.d.request_stop("test") == "idle"


def test_stop_robot_sends_a_stop_move_after_a_failed_stop(tmp_path, registry):
    failed = exec_result("timeout", stop_move=stop_move_result(StopCause.STEP_TIMEOUT, ok=False))
    r = Rig(tmp_path, registry, [plan(walk())], [failed])
    assert r.run().outcome == "STOP_FAILED"
    assert r.d.request_stop("test") == "idle" and r.executor.stop_moves == []
    result = r.d.stop_robot()
    assert result is not None and result.ok
    assert r.executor.stop_moves == ["operator"]


def test_stop_robot_sends_one_stop_move_at_a_time(tmp_path, registry):
    entered, release = threading.Event(), threading.Event()

    class SlowStop(FakeExecutor):
        def stop_move(self, reason):
            entered.set()
            release.wait(WAIT_S)
            return super().stop_move(reason)

    r = Rig(tmp_path, registry, [], executor=SlowStop())
    first = threading.Thread(target=r.d.stop_robot)
    first.start()
    assert entered.wait(WAIT_S)
    assert r.d.stop_robot() is None  # returns at once: the first is still sending
    release.set()
    first.join(WAIT_S)
    assert r.executor.stop_moves == ["operator"]
    assert r.d.stop_robot() is not None  # the next one sends again


def test_a_stop_while_the_task_is_ending_reaches_the_robot(tmp_path, registry):
    replies = []

    class StopWhileEnding(FakeExecutor):
        def stop_move(self, reason):
            if not replies:  # the ending task's own StopMove; the operator presses stop during it
                replies.append(r.d.request_stop("telegram"))
                replies.append(r.d.stop_robot())
            return super().stop_move(reason)

    r = Rig(tmp_path, registry, [done()], on_call=lambda _: r.d.request_stop("telegram"), executor=StopWhileEnding())
    assert r.run().outcome == "STOPPED"
    assert replies[0] == "idle" and replies[1].ok
    assert r.executor.stop_moves == ["operator", "operator"]


def test_a_stop_ends_only_its_own_task(tmp_path, registry):
    r = Rig(tmp_path, registry, [done(), done()], on_call=lambda _: r.d.request_stop("test"))
    assert r.run().outcome == "STOPPED"
    assert r.d.request_stop("test") == "idle"  # after the end there is nothing to stop
    r.planner.on_call = None
    assert r.run("next").outcome == "DONE"


def test_time_limit_between_steps(tmp_path, registry):
    rig = {}

    def step1(call):
        rig["r"].clock.advance(rig["r"].cfg.loop.task_time_limit_s + 1)
        return exec_result()

    r = Rig(tmp_path, registry, [plan(walk(), turn())], [step1])
    rig["r"] = r
    o = r.run()
    assert o.outcome == "TIME_LIMIT_EXCEEDED"
    assert r.executor.stop_moves == ["task_time_limit"]
    assert len(r.executor.runs) == 1


def _blocking_step(entered: threading.Event, release: threading.Event):
    def step(call):
        entered.set()
        release.wait(WAIT_S)
        return exec_result()

    return step


def test_busy(tmp_path, registry):
    entered, release = threading.Event(), threading.Event()
    r = Rig(tmp_path, registry, [plan(walk()), done()], [_blocking_step(entered, release)])
    out = {}
    th = threading.Thread(target=lambda: out.setdefault("o", r.run()))
    th.start()
    assert entered.wait(WAIT_S)
    assert r.d.is_busy()
    with pytest.raises(BusyError):
        r.d.run_task("another", source="test")
    assert len(r.planner.calls) == 1
    release.set()
    th.join(WAIT_S)
    assert out["o"].outcome == "DONE"
    assert not r.d.is_busy()


def test_internal_error_then_next_task(tmp_path, registry):
    r = Rig(tmp_path, registry, [plan(walk()), done()], [RuntimeError("boom")])
    o = r.run()
    assert o.outcome == "INTERNAL_ERROR"
    assert "RuntimeError" in o.message and o.run_id in o.message
    assert r.executor.kills == ["shutdown"]
    assert r.executor.stop_moves == ["internal_error"]
    assert len(records(o, "exception")) == 1
    assert not r.d.is_busy()
    assert r.run("next").outcome == "DONE"


def test_internal_error_kill_raises_stop_move_fails_task_end_still_written(tmp_path, registry):
    class RaisingExecutor(FakeExecutor):
        def kill_current(self, cause):
            super().kill_current(cause)
            raise OSError("kill failed")

        def stop_move(self, reason):  # never raises: a failed fallback carries its error in stderr_tail
            self.stop_moves.append(reason)
            return stop_move_result(reason, ok=False).model_copy(update={"stderr_tail": "stop_move exploded"})

    ex = RaisingExecutor([RuntimeError("boom")])
    r = Rig(tmp_path, registry, [plan(walk()), done()], executor=ex)
    o = r.run()
    assert o.outcome == "INTERNAL_ERROR"
    assert o.stop_move_failed
    assert ex.stop_moves == ["internal_error"]
    (sm,) = records(o, "stop_move")
    assert sm["ok"] is False and "stop_move exploded" in sm["stderr_tail"]
    (end,) = records(o, "task_end")
    assert end["outcome"] == "INTERNAL_ERROR" and end["stop_move_failed"] is True
    index = r.cfg.run_log_dir / "index.jsonl"
    rows = [json.loads(line) for line in index.read_text(encoding="utf-8").splitlines()]
    assert rows[-1]["run_id"] == o.run_id and rows[-1]["outcome"] == "INTERNAL_ERROR"
    assert not r.d.is_busy()


def test_log_folder_from_provider_and_backend(tmp_path, registry):
    r = Rig(tmp_path, registry, [done()], llm={"provider": "openrouter", "model": "some/free-model"})
    o = r.run()
    folder = r.cfg.log.dir / "openrouter" / "stub"
    assert Path(o.log_path).parent == folder
    (row,) = [json.loads(line) for line in (folder / "index.jsonl").read_text(encoding="utf-8").splitlines()]
    assert row["provider"] == "openrouter" and row["backend"] == "stub" and row["thinking"] is None
    assert records(o, "task_start")[0]["config"]["llm"]["provider"] == "openrouter"


class _TaskEndFails(RunLog):
    def emit(self, event):
        if isinstance(event, TaskEnd):
            raise OSError("disk full")
        super().emit(event)


class _TaskEndFailsFactory(RunLogFactory):
    def open(self, run_id, t_start_mono, *, clock=time.monotonic):
        log = super().open(run_id, t_start_mono, clock=clock)
        log.close()  # reopened in append mode as the failing log
        return _TaskEndFails(
            log.path,
            session=self.session,
            session_id=self.session_id,
            run_id=run_id,
            t_start_mono=t_start_mono,
            clock=clock,
        )


def test_task_end_write_fails_index_row_still_written(tmp_path, registry, capsys):
    r = Rig(tmp_path, registry, [done()], runlog=_TaskEndFailsFactory)
    o = r.run()
    assert o.outcome == "DONE"
    assert records(o, "task_end") == []
    index = r.cfg.run_log_dir / "index.jsonl"
    rows = [json.loads(line) for line in index.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 1
    assert rows[0]["run_id"] == o.run_id and rows[0]["outcome"] == "DONE"
    err = capsys.readouterr().err
    assert "task_end" in err and "OSError: disk full" in err
    assert not r.d.is_busy()


def test_previous_task(tmp_path, registry):
    r = Rig(tmp_path, registry, [done("first done"), done("second done")])
    r.run("first task")
    r.run("second task")
    assert "Task: first task\nOutcome: DONE\nMessage: first done" in r.user(1)
    assert r.d.previous is not None
    assert r.d.previous.task == "second task"


def test_robot_state(tmp_path, registry):
    sit = PlanStep(skill="sit", params={})
    timeout = exec_result("timeout", stop_move=stop_move_result(StopCause.STEP_TIMEOUT))
    near = ObstacleDistances(front=0.4)
    r = Rig(
        tmp_path,
        registry,
        [plan(sit), done(), plan(walk()), done()],
        [exec_result(skill="sit", posture="sitting", obstacle_m=near), timeout],
    )
    no_pose = "Position: unavailable"  # the fake states carry no position
    r.run("sit down")
    assert f"Posture: standing\n{no_pose}\nObstacles (m): unavailable" in r.user(0)
    # the step's state_after
    assert f"Posture: sitting\n{no_pose}\nObstacles (m): front 0.4, left no reading, right no reading" in r.user(1)
    o = r.run("walk")
    # the fresh read, not the last state
    assert f"Posture: standing\n{no_pose}\nObstacles (m): unavailable" in r.user(2)
    assert f"Posture: unknown\n{no_pose}\nObstacles (m): unavailable" in r.user(3)  # killed step without state_after
    assert o.final_posture == "unknown"


def test_first_plan_sees_fresh_state(tmp_path, registry):
    """The first plan sees the fresh read; task_start records robot_io; the task's stream is closed."""
    executor = FakeExecutor([exec_result(skill="sit", posture="sitting")], fresh=state("sitting"))
    r = Rig(tmp_path, registry, [plan(PlanStep(skill="sit", params={})), done()], executor=executor)
    o = r.run()
    assert "Posture: sitting" in r.user(0)  # Rig starts the dispatcher standing
    assert executor.fresh_reads == [True, False]  # task start, then pre-step; the replan uses the step's state_after
    start = records(o, "task_start")[0]
    assert (start["robot_io"], start["state_error"]) == ("service", None)
    [stream] = executor.streams
    assert stream.closed and stream.path == Path(o.log_path).with_name(Path(o.log_path).stem + ".state_stream.jsonl")
    index = json.loads((Path(o.log_path).parent / "index.jsonl").read_text(encoding="utf-8"))
    assert index["robot_io"] == "service"


def test_failed_fresh_read_ends_task_before_planning(tmp_path, registry):
    r = Rig(tmp_path, registry, [done()], executor=FakeExecutor(fresh_fails=True))
    o = r.run()
    assert (o.outcome, o.llm_calls, r.planner.calls, r.executor.streams) == ("STATE_UNAVAILABLE", 0, [], [])
    assert o.message == "Stopped: the robot state could not be read (ServiceUnavailable: no robot service)."
    start = records(o, "task_start")[0]
    assert (start["posture"], start["state_age_ms"]) == ("unknown", None)
    assert start["state_error"] == "ServiceUnavailable: no robot service"
    assert r.executor.stop_moves == [StopCause.STATE_UNAVAILABLE]  # unknown state: always StopMove
    assert [rec["type"] for rec in records(o)] == ["task_start", "stop_move", "task_end"]
    assert records(o, "task_end")[0]["outcome"] == "STATE_UNAVAILABLE"


def test_stop_during_fresh_read_ends_task_without_planning(tmp_path, registry):
    replies = []

    class StopDuringRead(FakeExecutor):
        def fresh_state(self):
            replies.append(r.d.request_stop("telegram"))  # the read is slow; the operator stops meanwhile
            return state("standing")

    r = Rig(tmp_path, registry, [done()], executor=StopDuringRead())
    o = r.run()
    assert (replies, o.outcome, o.llm_calls, r.planner.calls) == (["stopping"], "STOPPED", 0, [])
    assert r.executor.stop_moves == [StopCause.OPERATOR]
    types = [rec["type"] for rec in records(o)]
    assert types[:2] == ["task_start", "stop_requested"]
    assert records(o, "stop_requested")[0]["during"] == "starting"


def test_stop_move_failure_warns(tmp_path, registry):
    def step1(call):
        call["stop_event"].set()
        return exec_result()

    r = Rig(tmp_path, registry, [plan(walk(), turn())], executor=FakeExecutor([step1], stop_move_ok=False))
    o = r.run()
    assert o.outcome == "STOPPED"
    assert o.stop_move_failed is True
    assert o.message.endswith(operator_messages.STOP_MOVE_WARNING)


def test_fault_lookup(tmp_path, registry):
    r = Rig(
        tmp_path,
        registry,
        [plan(walk(), turn(), detect()), done()],
        [exec_result()] * 3,
        stub={"faults": [{"step": 2, "kind": "error"}]},
    )
    r.run()
    assert [c["fault"] for c in r.executor.runs] == [None, "error", None]


def test_shutdown_while_step_blocks(tmp_path, registry):
    entered, release = threading.Event(), threading.Event()

    def on_kill(cause):
        if cause == "shutdown":
            release.set()

    executor = FakeExecutor([_blocking_step(entered, release)], on_kill=on_kill)
    r = Rig(tmp_path, registry, [plan(walk())], executor=executor)
    out = {}
    th = threading.Thread(target=lambda: out.setdefault("o", r.run()))
    th.start()
    assert entered.wait(WAIT_S)
    r.d.shutdown(0.2)
    assert executor.kills == ["operator", "shutdown"]
    assert "shutdown" in executor.stop_moves
    th.join(WAIT_S)
    assert out["o"].outcome == "STOPPED"
    assert records(out["o"], "stop_requested")[0]["source"] == "shutdown"


# --- branches not reached by the tests above --------------------------------------------


def test_invalid_reply_at_call_budget_skips_retry(tmp_path, registry):
    r = Rig(tmp_path, registry, [{"status": "PLAN", "steps": []}], loop={"max_llm_calls": 1})
    o = r.run()
    assert o.outcome == "CALL_BUDGET_EXHAUSTED"
    assert len(r.planner.calls) == 1


def test_precheck_rejection_reaches_failure_budget(tmp_path, registry):
    r = Rig(tmp_path, registry, [plan(walk(99))], loop={"max_failures": 1})
    o = r.run()
    assert o.outcome == "FAILURE_BUDGET_EXHAUSTED"
    assert r.executor.runs == []


def test_stop_during_schema_retry_call(tmp_path, registry):
    planner_ref = {}

    def on_call(call_index):
        if call_index == 2:
            planner_ref["p"].calls[-1]["stop_event"].set()

    r = Rig(tmp_path, registry, [{"status": "PLAN", "steps": []}, plan(walk())], on_call=on_call)
    planner_ref["p"] = r.planner
    o = r.run()
    assert o.outcome == "STOPPED"
    assert len(r.planner.calls) == 2
    assert r.executor.runs == []


@pytest.mark.parametrize(
    "step",
    [
        exec_result("timeout", stop_move=stop_move_result(StopCause.STEP_TIMEOUT, ok=False)),
        exec_result(  # the service's own StopMove ending the walk failed, then the fallback too
            "error",
            error_code="sdk_error",
            error_message="StopMove returned 99",
            stop_move=stop_move_result(StopCause.SERVICE_STOP_FAILED, ok=False),
        ),
    ],
)
def test_failed_stop_with_the_service_alive_ends_the_task_with_no_further_call(tmp_path, registry, step):
    executor = FakeExecutor([step])
    r = Rig(tmp_path, registry, [plan(walk(), turn())], executor=executor)
    o = r.run()
    assert (o.outcome, o.llm_calls, len(r.planner.calls), len(executor.runs)) == ("STOP_FAILED", 1, 1, 1)
    assert o.stop_move_failed is True
    assert o.message == "Stopped: the robot may still be moving." + operator_messages.STOP_MOVE_WARNING  # one warning
    assert [rec["type"] for rec in records(o)][-3:] == ["step_result", "stop_move", "task_end"]


@pytest.mark.parametrize(
    ("cause", "outcome"),
    [(StopCause.OPERATOR, "STOPPED"), (StopCause.TASK_TIME_LIMIT, "TIME_LIMIT_EXCEEDED")],
)
def test_interrupted_step_with_a_failed_stop_keeps_its_outcome(tmp_path, registry, cause, outcome):
    step = exec_result("interrupted", interrupt_cause=cause, stop_move=stop_move_result(cause, ok=False))
    r = Rig(tmp_path, registry, [plan(walk())], [step])
    o = r.run()
    assert (o.outcome, o.llm_calls) == (outcome, 1)
    assert o.stop_move_failed is True
    assert o.message.endswith(operator_messages.STOP_MOVE_WARNING)


def test_dispatcher_stop_move_updates_posture(tmp_path, registry):
    def step1(call):
        call["stop_event"].set()
        return exec_result()

    r = Rig(tmp_path, registry, [plan(walk(), turn())], executor=FakeExecutor([step1], stop_move_posture="sitting"))
    o = r.run()
    assert o.outcome == "STOPPED"
    assert o.final_posture == "sitting"


def test_llm_retry_record_keys_and_values(tmp_path, registry):
    retry = InfraRetry(
        call_index=1, attempt=1, error_type="APIStatusError", status_code=529, attempt_latency_ms=12.5, sleep_s=1.0
    )
    r = Rig(tmp_path, registry, [done()], on_call=lambda _: r.planner.calls[-1]["on_infra_retry"](retry))
    (rec,) = records(r.run(), "llm_retry")
    assert list(rec)[6:] == ["call_index", "attempt", "error_type", "status_code", "attempt_latency_ms", "sleep_s"]
    assert [rec[k] for k in list(rec)[6:]] == [1, 1, "APIStatusError", 529, 12.5, 1.0]


def test_llm_interrupted_time_limit(tmp_path, registry):
    r = Rig(tmp_path, registry, [LLMInterrupted(StopCause.TASK_TIME_LIMIT)])
    o = r.run()
    assert o.outcome == "TIME_LIMIT_EXCEEDED"
    assert r.executor.stop_moves == ["task_time_limit"]


def test_shutdown_idle_is_noop(tmp_path, registry):
    r = Rig(tmp_path, registry, [])
    r.d.shutdown(1.0)
    assert (r.executor.kills, r.executor.stop_moves) == ([], [])


def test_shutdown_closes_executor(tmp_path, registry):
    r = Rig(tmp_path, registry, [])
    r.d.shutdown(0)
    assert r.executor.closed


def test_shutdown_task_ends_within_wait(tmp_path, registry):
    """The operator kill ends the step in time: no shutdown kill and no extra StopMove."""
    entered, release = threading.Event(), threading.Event()
    executor = FakeExecutor([_blocking_step(entered, release)], on_kill=lambda c: release.set())
    r = Rig(tmp_path, registry, [plan(walk())], executor=executor)
    out = {}
    th = threading.Thread(target=lambda: out.setdefault("o", r.run()))
    th.start()
    assert entered.wait(WAIT_S)
    r.d.shutdown(WAIT_S)
    th.join(WAIT_S)
    assert out["o"].outcome == "STOPPED"
    assert executor.kills == ["operator"]
    assert executor.stop_moves == ["operator"]


class _OpenFailsFactory(RunLogFactory):
    def open(self, *args, **kwargs):
        raise OSError("read-only file system")


def test_log_open_fails_internal_error_without_index_row(tmp_path, registry):
    r = Rig(tmp_path, registry, [done()], runlog=_OpenFailsFactory)
    o = r.run()
    assert o.outcome == "INTERNAL_ERROR" and o.log_path == ""
    assert not (r.cfg.run_log_dir / "index.jsonl").exists()
    assert not r.d.is_busy()


def lost_step(*, stop_ok=True, outcome: ExecOutcome = "error", interrupt_cause=None):
    stop = stop_move_result(StopCause.ROBOT_SERVICE_LOST, ok=stop_ok, service_lost=True)
    return exec_result(outcome, interrupt_cause=interrupt_cause, stop_move=stop)


@pytest.mark.parametrize(
    ("stop_ok", "message"),
    [
        (True, "Stopped: the robot control service was lost (the fallback stop was confirmed)."),
        (
            False,
            "Stopped: the robot control service was lost (the fallback stop failed)."
            + operator_messages.STOP_MOVE_WARNING,
        ),
    ],
)
def test_service_loss_ends_the_task_with_no_further_call(tmp_path, registry, stop_ok, message):
    executor = FakeExecutor([lost_step(stop_ok=stop_ok)])
    r = Rig(tmp_path, registry, [plan(walk(), turn())], executor=executor)
    o = r.run()
    assert (o.outcome, o.llm_calls, o.message) == ("ROBOT_SERVICE_LOST", 1, message)
    assert o.stop_move_failed is not stop_ok
    assert executor.fresh_reads == [True, False] and len(executor.runs) == 1  # the turn never ran, nor its read
    assert [rec["type"] for rec in records(o)][-3:] == ["step_result", "stop_move", "task_end"]


def test_service_loss_during_a_stop_keeps_the_stop_outcome(tmp_path, registry):
    executor = FakeExecutor([lost_step(outcome="interrupted", interrupt_cause=StopCause.OPERATOR)])
    o = Rig(tmp_path, registry, [plan(walk())], executor=executor).run()
    assert (o.outcome, o.llm_calls) == ("STOPPED", 1)


# --- watch (dispatcher/docs/loop-and-context.md) --------------------------------------------------------------------


def watch_plan(*steps, watch=()):
    return Plan(status="PLAN", steps=list(steps), watch=list(watch))


def stop(step, *entries):
    """``step`` with ``stop_on``; an entry is a class or ``(class, within_m)``."""
    pairs = [(e, None) if isinstance(e, str) else e for e in entries]
    return step.model_copy(update={"stop_on": [StopOn.model_validate({"class": c, "within_m": w}) for c, w in pairs]})


def test_watch_runs_after_ok_turn_and_walk_only_and_stop_on_ends_the_plan_only_on_its_step(tmp_path, registry):
    chair = Sighting(angle_deg=12.0, distance_m=1.8, confidence=0.9)
    watches = [
        WatchResult(seen={"chair": chair}, duration_ms=200.0),  # step 2 has no stop_on: the plan goes on
        WatchResult(seen={"chair": chair, "person": None}, duration_ms=300.0),
    ]
    executor = FakeExecutor([exec_result()] * 3, fresh=state("standing"), watches=watches)
    p = watch_plan(detect(), walk(), stop(turn(), "chair"), walk(), watch=["chair", "person"])
    r = Rig(tmp_path, registry, [p, done()], executor=executor)
    o = r.run()
    assert o.outcome == "DONE"
    assert executor.watched == [("chair", "person")] * 2  # not after detect_object; the last walk never ran
    assert reasons(o) == ["initial", "watch_hit"]
    user = r.user(1)
    assert (
        "3. turn(direction=left, angle_deg=90; stop_on=chair) -> ok\n   watch: chair 12° 1.8 m; person not seen" in user
    )
    assert "## Remaining plan\n(none)" in user
    assert prompts.notice("watch_hit", n=3, skill="turn", hits="chair at 1.8 m") in user
    steps = records(o, "step_result")
    assert [(s["watch"], s["watch_ms"], s["watch_error"]) for s in steps] == [
        (None, None, None),
        ({"chair": chair.model_dump()}, 200.0, None),
        ({"chair": chair.model_dump(), "person": None}, 300.0, None),
    ]
    assert records(o, "plan")[0]["plan"]["steps"][2]["stop_on"] == [{"class": "chair", "within_m": None}]
    assert records(o, "plan")[0]["watch_dropped"] == []


def test_wake_on_goes_to_the_wait_step_and_the_plan_goes_on(tmp_path, registry):
    woke = {"woke_on": "person", "angle_deg": 10.0, "distance_m": 1.5, "confidence": 0.9, "waited_s": 2.1}
    executor = FakeExecutor(
        [exec_result(skill="wait", observations={**woke, "wake_checks": 3, "wake_failed": 0}), exec_result()],
        fresh=state("standing"),
    )
    entries = [{"class": "Person", "within_m": 2}, {"class": "person"}, {"class": "dog"}]
    wait = PlanStep(skill="wait", params={}, wake_on=[StopOn.model_validate(e) for e in entries])
    r = Rig(tmp_path, registry, [watch_plan(wait, walk(), watch=["dog"]), done()], executor=executor)
    o = r.run()
    assert reasons(o) == ["initial", "plan_complete"]  # a wake ends the wait, never the plan
    assert [run["wake_on"] for run in executor.runs] == [[("person", 2.0), ("dog", None)], []]
    assert executor.watched == [("dog",)]  # no watch after the wait; the walk's watch as before
    assert (
        "1. wait(seconds=5; wake_on=person within 2 m, dog) -> ok: woke_on=person, angle_deg=10, distance_m=1.5, "
        "confidence=0.9, waited_s=2.1, wake_failed=0" in r.user(1)
    )
    assert records(o, "step_result")[0]["ref"]["wake_on"] == [
        {"class": "person", "within_m": 2.0},
        {"class": "dog", "within_m": None},
    ]


def test_stop_on_within_m_needs_a_distance_at_or_under_it(tmp_path, registry):
    def seen(d):
        return WatchResult(seen={"chair": Sighting(angle_deg=0.0, distance_m=d, confidence=0.9)}, duration_ms=1.0)

    executor = FakeExecutor([exec_result()] * 3, fresh=state("standing"), watches=[seen(None), seen(1.8), seen(0.9)])
    p = watch_plan(*[stop(walk(), ("chair", 1.0))] * 3)
    r = Rig(tmp_path, registry, [p, done()], executor=executor)
    o = r.run()
    assert reasons(o) == ["initial", "watch_hit"] and len(executor.watched) == 3
    user = r.user(1)
    # a class only in the step's stop_on is on its watch line too; the step line shows the condition
    assert (
        "2. walk(direction=forward, distance_m=0.5; stop_on=chair within 1 m) -> ok\n   watch: chair 0° 1.8 m" in user
    )
    assert prompts.notice("watch_hit", n=3, skill="walk", hits="chair at 0.9 m (within_m 1)") in user


def test_a_watch_error_shows_unavailable_and_is_not_a_failure(tmp_path, registry):
    error = SkillError(code="vision_unavailable", message="VisionUnavailable: no reply within 5s")
    executor = FakeExecutor(
        [exec_result()] * 2, fresh=state("standing"), watches=[WatchResult(seen=None, duration_ms=5000.0, error=error)]
    )
    r = Rig(tmp_path, registry, [watch_plan(stop(walk(), "chair"), turn()), done()], executor=executor)
    o = r.run()
    assert o.outcome == "DONE" and o.failures == 0
    assert reasons(o) == ["initial", "plan_complete"]
    assert "1. walk(direction=forward, distance_m=0.5; stop_on=chair) -> ok\n   watch: unavailable\n2." in r.user(1)
    first = records(o, "step_result")[0]
    assert first["watch"] is None and first["watch_ms"] == 5000.0
    assert first["watch_error"] == {"code": "vision_unavailable", "message": "VisionUnavailable: no reply within 5s"}
