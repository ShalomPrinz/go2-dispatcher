"""context.py: step rendering and the user message, with golden files (dispatcher/docs/loop-and-context.md)."""

from __future__ import annotations

import math
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from contract.policy import MotionCost
from contract.schema import SCHEMA_VERSION
from dispatcher.context import (
    ContextInput,
    Feedback,
    build_user_message,
    format_value,
    position_line,
    render_remaining,
    render_step,
    robot_block,
    schema_retry_message,
    task_pose,
)
from dispatcher.models import (
    GoalMiss,
    ObstacleDistances,
    ProcessRun,
    RobotState,
    Sighting,
    SkillError,
    SkillResponse,
    StepDispatch,
    StepRef,
    StepResult,
    StopOn,
    TaskSummary,
)
from dispatcher.planning.budget import MotionBudget
from dispatcher.planning.plan import PlanStep
from dispatcher.registry import Registry
from dispatcher.tests.helpers import BUILTIN_SKILLS_DIR
from tests.helpers import REPO_ROOT

GOLDEN = REPO_ROOT / "dispatcher" / "tests" / "golden"
SECTION_ORDER = [
    "## Previous task",
    "## Robot",
    "## Task",
    "## Budget",
    "## Executed so far",
    "## Remaining plan",
    "## Notice",
]
TASK = "Walk forward, then  find the chair"  # verbatim: inner double space kept


@pytest.fixture(scope="module")
def registry() -> Registry:
    return Registry.load(BUILTIN_SKILLS_DIR)


def check_golden(name: str, text: str, update: bool) -> None:
    path: Path = GOLDEN / name
    if update:
        path.write_text(text, encoding="utf-8")
    assert text == path.read_text(encoding="utf-8")


def response(skill: str, *, observations=None, error=None, posture=None) -> SkillResponse:
    state = RobotState(t=0.0, backend="stub", posture=posture) if posture else None
    return SkillResponse(
        schema_version=SCHEMA_VERSION,
        skill=skill,
        status="error" if error else "ok",
        observations=observations or {},
        error=SkillError(code="sdk_error", message=error) if error else None,
        state_after=state,
    )


def dispatched(index: int) -> StepDispatch:
    return StepDispatch(index=index, timeout_s=10.0, motion_cost=MotionCost())


def ok_step(index, skill, params, *, plan_step=None, call_index=1, observations=None):
    return StepResult(
        dispatch=dispatched(index),
        ref=StepRef(call_index=call_index, plan_step=plan_step or index, skill=skill, params=params),
        outcome="ok",
        process=ProcessRun(response=response(skill, observations=observations), exit_code=0, pid=1),
    )


def pose(x: float, y: float, yaw_deg: float, **kw: Any) -> RobotState:
    return RobotState(
        t=0.0, backend="stub", posture="standing", position=[x, y, 0.3], imu_rpy=[0.0, 0.0, math.radians(yaw_deg)], **kw
    )


ORIGIN = pose(1.0, 2.0, 90.0)
STANDING = pose(0.6, 3.2, 180.0, obstacle_m=ObstacleDistances(front=1.234, left=0.6, right=0.0))
POSITION = "Position: 1.2 m forward, 0.4 m left of the task's start, facing 90° left"
UNAVAILABLE = "Position: unavailable"


def make_input(budget: MotionBudget | None = None, **kw: Any) -> ContextInput:
    base = ContextInput(
        task=TASK,
        state=STANDING,
        origin=ORIGIN,
        budget=budget or MotionBudget(10.0, 720.0),
        failures=0,
        max_failures=3,
        llm_calls=0,
        max_llm_calls=20,
        history_k=10,
    )
    return replace(base, **kw)


def used_budget(distance=0.0, rotation=0.0) -> MotionBudget:
    b = MotionBudget(10.0, 720.0)
    b.charge(MotionCost(distance_m=distance, rotation_deg=rotation))
    return b


# --- render -----------------------------------------------------------------------------


def test_format_value():
    assert format_value("chair") == "chair"
    assert format_value(1.0) == "1"
    assert format_value(0.25) == "0.25"
    assert format_value(3) == "3"
    assert format_value(True) == "true"
    assert format_value(False) == "false"
    assert format_value(None) == "null"
    assert format_value([1, 2]) == "[1, 2]"


def test_params_declared_order_then_extra(registry):
    sr = StepResult(
        ref=StepRef(
            call_index=1, plan_step=1, skill="walk", params={"speed": 2, "distance_m": 1.5, "direction": "forward"}
        ),
        outcome="rejected",
        error_message="unknown parameter 'speed' for skill walk",
    )
    assert render_step(sr, registry, numbered=True) == (
        "- rejected before running: walk(direction=forward, distance_m=1.5, speed=2) -> "
        "rejected: unknown parameter 'speed' for skill walk"
    )


def test_unknown_skill_received_order(registry):
    sr = StepResult(
        ref=StepRef(call_index=1, plan_step=2, skill="jump", params={"b": "x", "a": 1}),
        outcome="rejected",
        error_message="unknown skill",
    )
    assert "jump(b=x, a=1)" in render_step(sr, registry, numbered=True)


def test_ok_observations_only_context_keys(registry):
    sr = ok_step(
        4,
        "detect_object",
        {"target": "chair"},
        observations={
            "target": "chair",
            "object_found": True,
            "angle_deg": 12.4,
            "distance_m": 1.25,
            "confidence": 0.87,
            "bbox": [1, 2, 3, 4],
            "inference_ms": 120.5,
        },
    )
    assert render_step(sr, registry, numbered=True) == (
        "4. detect_object(target=chair) -> ok: object_found=true, angle_deg=12.4, distance_m=1.25, confidence=0.87"
    )
    walk = ok_step(1, "walk", {"direction": "forward", "distance_m": 1.0}, observations={"duration_s": 2.0})
    assert render_step(walk, registry, numbered=True) == "1. walk(direction=forward, distance_m=1) -> ok"
    assert render_step(walk, registry, numbered=False) == "walk(direction=forward, distance_m=1) -> ok"


def test_a_measured_goal_miss_shows_measured_against_expected(registry):
    walk = ok_step(1, "walk", {"direction": "forward", "distance_m": 1.0}).model_copy(
        update={
            "verification": "failed",
            "goal_misses": [GoalMiss(key="position_delta", measured=0.4213, expected=1.0)],
        }
    )
    assert render_step(walk, registry, numbered=True) == (
        "1. walk(direction=forward, distance_m=1) -> ok; verification failed: moved 0.42 m of 1.00 m"
    )
    turn = ok_step(2, "turn", {"direction": "right", "angle_deg": 90}).model_copy(
        update={"verification": "failed", "goal_misses": [GoalMiss(key="yaw_delta", measured=-29.6, expected=90)]}
    )
    assert render_step(turn, registry, numbered=False).endswith("; verification failed: turned -30 deg of 90 deg")
    fell = turn.model_copy(update={"faults": ["fallen"]})  # faults take precedence
    assert render_step(fell, registry, numbered=False).endswith("; verification failed: the robot fell")


def test_long_error_cut_to_200(registry):
    msg = "x" * 250
    sr = StepResult(
        dispatch=dispatched(1),
        ref=StepRef(call_index=1, plan_step=1, skill="sit", params={}),
        outcome="error",
        error_message=msg,
        process=ProcessRun(response=response("sit", error="y"), exit_code=1, pid=1),
    )
    line = render_step(sr, registry, numbered=True)
    prefix = "1. sit() -> error: "
    assert line.startswith(prefix)
    rendered = line[len(prefix) :]
    assert len(rendered) == 200 and rendered == "x" * 199 + "…"


def test_render_remaining(registry):
    step = PlanStep(skill="turn", params={"angle_deg": 90, "direction": "left"})
    assert render_remaining(3, step, registry, "pending") == "3. turn(direction=left, angle_deg=90) [pending]"


# --- context (golden) ------------------------------------------------------------------------


def test_first_call(registry, update_golden):
    text = build_user_message(make_input(), registry)
    positions = [text.index(h) for h in SECTION_ORDER]
    assert positions == sorted(positions)
    assert f"## Task\n{TASK}\n\n" in text
    check_golden("context_first_call.txt", text, update_golden)


def test_after_checkpoint(registry, update_golden):
    plan = [
        PlanStep(skill="walk", params={"direction": "forward", "distance_m": 1.5}),
        PlanStep(skill="detect_object", params={"target": "chair"}),
        PlanStep(
            skill="turn",
            params={"direction": "left"},
            stop_on=[
                StopOn.model_validate({"class": "chair", "within_m": 1.5}),
                StopOn.model_validate({"class": "tv"}),
            ],
        ),
    ]
    steps = [ok_step(1, "walk", {"direction": "forward", "distance_m": 1.5})]
    inp = make_input(
        budget=used_budget(distance=1.5),
        llm_calls=1,
        steps=steps,
        feedback=Feedback.checkpoint(plan, stop_at=1),
    )
    text = build_user_message(inp, registry)
    assert "2. detect_object(target=chair) [pending]" in text
    assert "3. turn(direction=left; stop_on=chair within 1.5 m, tv) [pending]" in text
    assert "You asked to review results after step 1 of your previous plan." in text
    check_golden("context_checkpoint.txt", text, update_golden)


def test_after_watch_hit(registry, update_golden):
    walk = {"direction": "forward", "distance_m": 1.0}
    turn = {"direction": "left", "angle_deg": 45}
    unavailable = ok_step(1, "walk", walk).model_copy(
        update={"watch_ms": 5000.0, "watch_error": SkillError(code="vision_unavailable", message="no reply")}
    )
    seen = {
        "chair": Sighting(angle_deg=12.04, distance_m=1.8, confidence=0.9),
        "dog": Sighting(angle_deg=-30, distance_m=None, confidence=0.5),
        "person": None,
    }
    stop_on = [StopOn.model_validate({"class": "chair", "within_m": 2.0}), StopOn.model_validate({"class": "dog"})]
    hit = ok_step(2, "turn", turn)
    hit = hit.model_copy(
        update={"ref": hit.ref.model_copy(update={"stop_on": stop_on}), "watch": seen, "watch_ms": 300.0}
    )
    hits = [(stop_on[0], seen["chair"]), (stop_on[1], seen["dog"])]
    inp = make_input(llm_calls=1, steps=[unavailable, hit], feedback=Feedback.watch_hit(hit, hits))
    text = build_user_message(inp, registry)
    assert "1. walk(direction=forward, distance_m=1) -> ok\n   watch: unavailable\n2." in text
    assert "2. turn(direction=left, angle_deg=45; stop_on=chair within 2 m, dog) -> ok\n   watch: chair 12.04°" in text
    assert "   watch: chair 12.04° 1.8 m; dog -30° no distance; person not seen" in text
    assert "## Remaining plan\n(none)" in text
    assert "after step 2 (turn) because its stop_on was met: chair at 1.8 m (within_m 2); dog with no distance." in text
    check_golden("context_watch_hit.txt", text, update_golden)


def test_after_failure(registry, update_golden):
    steps = [
        ok_step(1, "turn", {"direction": "left", "angle_deg": 90}),
        StepResult(
            dispatch=dispatched(2),
            ref=StepRef(call_index=1, plan_step=2, skill="walk", params={"direction": "forward", "distance_m": 2.0}),
            outcome="error",
            error_code="sdk_error",
            error_message="Move returned 3104",
            process=ProcessRun(
                response=response("walk", error="Move returned 3104"),
                exit_code=1,
                pid=1,
                stderr_tail="SECRET traceback",
            ),
        ),
    ]
    plan = [PlanStep(skill="turn"), PlanStep(skill="walk"), PlanStep(skill="sit")]
    inp = make_input(
        budget=used_budget(distance=2.0, rotation=90.0),
        failures=1,
        llm_calls=1,
        steps=steps,
        feedback=Feedback.failure(plan, steps[1], 1, ran=2),
    )
    text = build_user_message(inp, registry)
    assert "3. sit() [abandoned]" in text
    assert "This is failure 1 of 3." in text
    assert "SECRET" not in text
    check_golden("context_failure.txt", text, update_golden)


def test_after_rejection(registry, update_golden):
    plan = [
        PlanStep(skill="turn", params={"direction": "right"}),
        PlanStep(skill="walk", params={"direction": "up", "distance_m": 9}),
    ]
    rejection = StepResult(
        ref=StepRef(call_index=2, plan_step=2, skill="walk", params=dict(plan[1].params)),
        outcome="rejected",
        error_code="bounds",
        error_message="parameter 'direction' for skill walk must be one of forward, backward, left, right, got 'up'",
    )
    steps = [ok_step(1, "sit", {}), rejection]
    inp = make_input(
        budget=used_budget(),
        failures=1,
        llm_calls=2,
        steps=steps,
        feedback=Feedback.failure(plan, rejection, 1, ran=0),
    )
    text = build_user_message(inp, registry)
    assert "- rejected before running: walk(direction=up, distance_m=9) -> rejected: " in text
    assert "1. turn(direction=right) [abandoned]\n2. walk(direction=up, distance_m=9) [abandoned]" in text
    assert "failed at step 2 (walk): rejected" in text
    check_golden("context_rejection.txt", text, update_golden)


def test_truncation_keeps_last_k(registry):
    steps = [ok_step(i, "sit", {}) for i in range(1, 16)]
    inp = make_input(steps=steps, history_k=10, llm_calls=1, feedback=Feedback.plan_complete())
    text = build_user_message(inp, registry)
    body = text.split("## Executed so far\n", 1)[1].split("\n\n", 1)[0].splitlines()
    assert len(body) == 1 + 10
    assert body[0] == "(5 earlier entries omitted)"
    assert body[1] == "6. sit() -> ok" and body[-1] == "15. sit() -> ok"


def test_stderr_never_leaks(registry):
    sr = StepResult(
        dispatch=dispatched(1),
        ref=StepRef(call_index=1, plan_step=1, skill="walk", params={"direction": "forward", "distance_m": 1.0}),
        outcome="malformed",
        error_message="no valid response line",
        process=ProcessRun(exit_code=1, pid=1, stderr_tail="SECRET"),
    )
    prev = TaskSummary(task="t", outcome="FAILURE_BUDGET_EXHAUSTED", message="m", last_step=sr)
    text = build_user_message(make_input(steps=[sr], previous=prev), registry)
    assert "SECRET" not in text


def test_previous_task_and_posture(registry, update_golden):
    last = StepResult(
        dispatch=dispatched(2),
        ref=StepRef(call_index=1, plan_step=2, skill="sit", params={}),
        outcome="ok",
        process=ProcessRun(response=response("sit", posture="sitting"), exit_code=0, pid=1),
    )
    prev = TaskSummary(task="sit down", outcome="DONE", message="I sat down.", last_step=last)
    text = build_user_message(
        make_input(state=RobotState(t=0.0, backend="stub", posture="sitting"), previous=prev), registry
    )
    assert text.startswith(
        "## Previous task\nTask: sit down\nOutcome: DONE\n"
        "Message: I sat down.\nLast step: sit() -> ok\n\n## Robot\nPosture: sitting\n"
        "Position: unavailable\nObstacles (m): unavailable\n"
    )
    check_golden("context_previous_task.txt", text, update_golden)

    no_step = TaskSummary(task="hi", outcome="ABORTED", message="Which way?", last_step=None)
    text = build_user_message(make_input(previous=no_step), registry)
    assert "Last step: (none)\n" in text


def test_schema_retry_appends_rejection(registry, update_golden):
    user = build_user_message(make_input(), registry)
    retry = schema_retry_message(user, ["PLAN needs at least one step", "status: bad value"])
    assert retry.startswith(user + "\n\n## Your previous reply was rejected\n")
    assert retry.endswith(
        "PLAN needs at least one step\nstatus: bad value\nCall submit_plan again with a corrected plan."
    )
    check_golden("context_schema_retry.txt", retry, update_golden)


def test_robot_block_obstacles():
    assert (
        robot_block(STANDING, ORIGIN) == f"Posture: standing\n{POSITION}\nObstacles (m): front 1.23, left 0.6, right 0"
    )
    no_left = RobotState(
        t=0.0, backend="stub", posture="standing", obstacle_m=ObstacleDistances(front=1.234, right=0.0)
    )
    assert (
        robot_block(no_left, ORIGIN)
        == f"Posture: standing\n{UNAVAILABLE}\nObstacles (m): front 1.23, left no reading, right 0"
    )
    no_obstacles = RobotState(t=0.0, backend="stub", posture="sitting")
    assert robot_block(no_obstacles, ORIGIN) == f"Posture: sitting\n{UNAVAILABLE}\nObstacles (m): unavailable"
    assert robot_block(None, ORIGIN) == f"Posture: unknown\n{UNAVAILABLE}\nObstacles (m): unavailable"


@pytest.mark.parametrize(
    ("origin", "state", "line"),
    [
        (ORIGIN, ORIGIN, "0 m forward, 0 m left of the task's start, facing 0° left"),
        (pose(0, 0, 0), pose(-1.04, -0.26, -45), "1 m backward, 0.3 m right of the task's start, facing 45° right"),
        # the turn wraps past ±180°, and the displacement is in the start's axes, not the robot's or the world's
        (pose(5, 5, 170), pose(3, 5, -170), "2 m forward, 0.3 m left of the task's start, facing 20° left"),
        (pose(0, 0, -170), pose(-0.02, 0.01, 170), "0 m forward, 0 m left of the task's start, facing 20° right"),
    ],
)
def test_position_is_relative_to_the_start_pose(origin, state, line):
    assert position_line(task_pose(origin, state)) == f"Position: {line}"


def test_position_is_unavailable_when_either_pose_is_incomplete():
    for broken in (None, replace(ORIGIN, position=None), replace(ORIGIN, imu_rpy=None)):
        assert position_line(task_pose(broken, STANDING)) == UNAVAILABLE
        assert position_line(task_pose(ORIGIN, broken)) == UNAVAILABLE
