"""End-to-end: ScriptedPlanner + real Executor + stub backend (tests/docs/testing.md)."""

from __future__ import annotations

import json
import math
import os
import signal
import threading
import time
from pathlib import Path

import pytest

from dispatcher.app import build_executor
from dispatcher.context import build_prompt_surface
from dispatcher.dispatcher import Dispatcher
from dispatcher.execution import Executor, stop_path
from dispatcher.execution.process import UtilityRun
from dispatcher.planning.plan import Plan, PlanStep
from dispatcher.registry import Registry
from dispatcher.runlog.format import INDEX_FILE, stream_path
from dispatcher.tests.helpers import BUILTIN_SKILLS_DIR, ScriptedPlanner, make_config, make_runlog
from services.backend import stub_state
from services.robot.client import RobotClient
from services.robot.protocol import StopSent
from tests.helpers.wait import wait_until
from tests.integration.alt_skills import SKILLS_DIR as ALT_SKILLS_DIR

pytestmark = pytest.mark.integration

TURN = PlanStep(skill="turn", params={"direction": "left", "angle_deg": 90})
DETECT = PlanStep(skill="detect_object", params={"target": "chair"})
WALK = PlanStep(skill="walk", params={"direction": "forward", "distance_m": 1.0})
STOP_AFTER_S = 0.5
STOP_WITHIN_S = 3.0


@pytest.fixture(scope="module")
def registry():
    return Registry.load(BUILTIN_SKILLS_DIR)


def build(tmp_path, registry, items, **cfg_over):
    cfg = make_config(tmp_path, **cfg_over)
    stub_state.reset(cfg.stub.initial_posture, cfg.stub.state_file)
    surface = build_prompt_surface(registry, cfg.loop.planning_horizon)
    planner = ScriptedPlanner(items, surface)
    executor = build_executor(cfg)
    d = Dispatcher(
        cfg, registry, planner, executor, runlog=make_runlog(cfg, planner)
    )  # the first fresh read starts the robot service
    return d, planner, cfg


def read_jsonl(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f]


def test_turn_then_detect(tmp_path, registry):
    d, _, cfg = build(
        tmp_path,
        registry,
        [Plan(status="PLAN", steps=[TURN, DETECT]), Plan(status="DONE", message="I see a chair.")],
        stub={"objects": {"chair": {"x": 0.0, "y": 2.0}}},  # left of the start pose, seen after the turn
    )
    try:
        o = d.run_task("turn left then look for a chair", source="test")  # the executor starts the vision service
    finally:
        d.shutdown(0)
    assert o.outcome == "DONE", o.message
    assert [s.outcome for s in o.steps] == ["ok", "ok"]
    assert [s.verification for s in o.steps] == ["verified", "verified"]  # yaw delta; self-reported
    assert o.steps[1].response is not None
    assert o.steps[1].response.observations["object_found"] is True

    recs = read_jsonl(o.log_path)
    types = [r["type"] for r in recs]
    for t in ("task_start", "llm_request", "llm_response", "plan", "task_end"):
        assert t in types
    assert types.count("step_start") == 2 and types.count("step_result") == 2
    starts = [r for r in recs if r["type"] == "step_start"]
    results = [r for r in recs if r["type"] == "step_result"]
    assert [r["dispatch"]["index"] for r in results] == [r["dispatch"]["index"] for r in starts] == [1, 2]
    assert types[0] == "task_start" and types[-1] == "task_end"
    assert all(r["usage"] for r in recs if r["type"] == "llm_response")
    seqs = [r["seq"] for r in recs]
    assert seqs == sorted(seqs) and len(set(seqs)) == len(seqs) and seqs[0] == 0

    index = read_jsonl(cfg.run_log_dir / INDEX_FILE)
    assert len(index) == 1 and index[0]["run_id"] == o.run_id
    assert index[0]["input_tokens"] == 200
    assert index[0]["model"] == cfg.llm.model and index[0]["thinking"] == cfg.llm.thinking


def test_position_line_follows_the_robot_from_each_tasks_start(tmp_path, registry):
    done = Plan(status="DONE", message="Done.")
    d, planner, _ = build(
        tmp_path, registry, [Plan(status="PLAN", steps=[WALK, TURN]), done, Plan(status="PLAN", steps=[WALK]), done]
    )
    try:
        d.run_task("walk, then turn left", source="test")
        d.run_task("walk", source="test")  # starts away from the world origin, facing left
    finally:
        d.shutdown(0)
    start = "Position: 0 m forward, 0 m left of the task's start, facing 0° left"
    lines = [next(x for x in c["user"].splitlines() if x.startswith("Position: ")) for c in planner.calls]
    assert lines == [
        start,
        "Position: 1 m forward, 0 m left of the task's start, facing 92° left",  # the stub's 90° turn ends at 91.7°
        start,
        "Position: 1 m forward, 0 m left of the task's start, facing 0° left",
    ]


def test_a_differently_named_skill_set_runs_by_its_declarations(tmp_path):
    """No skill name is known to the dispatcher: vision starts for the skill that declares uses_vision."""
    alt = Registry.load(ALT_SKILLS_DIR)
    assert alt.names() == ["peek", "spin"]
    spin = PlanStep(skill="spin", params={"direction": "left", "angle_deg": 90})
    peek = PlanStep(skill="peek", params={"target": "chair"})
    items = [
        Plan(status="PLAN", steps=[spin]),
        Plan(status="DONE"),
        Plan(status="PLAN", steps=[peek]),
        Plan(status="DONE"),
    ]
    d, _, cfg = build(tmp_path, alt, items, stub={"objects": {"chair": {"x": 0.0, "y": 2.0}}})
    assert isinstance(d.executor, Executor)
    try:
        turned = d.run_task("spin left", source="test")
        assert turned.outcome == "DONE", turned.message
        assert [(s.outcome, s.verification) for s in turned.steps] == [("ok", "verified")]
        assert abs(stub_state.read_state(cfg.stub.state_file).pose.yaw - math.pi / 2) < math.radians(10)
        assert d.executor.vision.pid is None  # spin does not declare uses_vision

        looked = d.run_task("look for a chair", source="test")
        assert looked.outcome == "DONE", looked.message
        assert [s.outcome for s in looked.steps] == ["ok"]
        assert d.executor.vision.pid is not None
        assert looked.steps[0].response is not None
        assert looked.steps[0].response.observations["object_found"] is True
    finally:
        d.shutdown(0)


def test_fault_at_step_two(tmp_path, registry):
    d, planner, _ = build(
        tmp_path,
        registry,
        [Plan(status="PLAN", steps=[TURN, TURN]), Plan(status="DONE", message="done anyway")],
        stub={"faults": [{"step": 2, "kind": "error"}]},
    )
    try:
        o = d.run_task("turn twice", source="test")
    finally:
        d.shutdown(0)
    assert o.outcome == "DONE"
    assert [s.outcome for s in o.steps] == ["ok", "error"]
    assert o.steps[1].dispatch is not None
    assert o.steps[1].dispatch.fault == "error"
    assert o.failures == 1
    assert "Your previous plan failed at step 2 (turn): error." in planner.calls[1]["user"]


def test_stop_during_hang(tmp_path, registry):
    d, _, _ = build(
        tmp_path, registry, [Plan(status="PLAN", steps=[TURN])], stub={"faults": [{"step": 1, "kind": "hang"}]}
    )
    timer = threading.Timer(STOP_AFTER_S, d.request_stop, args=("test",))
    t0 = time.monotonic()
    timer.start()
    try:
        o = d.run_task("turn", source="test")
    finally:
        timer.cancel()
        d.shutdown(0)
    assert time.monotonic() - t0 < STOP_WITHIN_S
    assert o.outcome == "STOPPED"
    sm = [r for r in read_jsonl(o.log_path) if r["type"] == "stop_move"]
    assert sm and all(r["ok"] is True for r in sm)
    assert any(r["type"] == "stop_requested" for r in read_jsonl(o.log_path))


def _service(d):
    assert isinstance(d.executor, Executor)
    return d.executor.robot


def _kill_service(d):
    pid = _service(d).pid
    assert pid is not None
    os.kill(pid, signal.SIGKILL)
    wait_until(lambda: _service(d).pid is None, STOP_WITHIN_S, 0.01)


def crash_faults(*steps):
    return {"faults": [{"step": n, "kind": "service_crash"} for n in steps]}


def test_service_crash_mid_walk_ends_the_task_and_the_next_task_restarts_it(tmp_path, registry):
    items = [Plan(status="PLAN", steps=[TURN, WALK, TURN]), Plan(status="PLAN", steps=[TURN]), Plan(status="DONE")]
    d, planner, cfg = build(tmp_path, registry, items, stub=crash_faults(2))  # per task: the next task has no step 2
    try:
        o = d.run_task("turn and walk", source="test")
        assert o.outcome == "ROBOT_SERVICE_LOST", o.message
        assert "the fallback stop was confirmed" in o.message and not o.stop_move_failed
        assert o.llm_calls == 1 and len(planner.calls) == 1  # no further LLM call
        assert [s.outcome for s in o.steps] == ["ok", "error"]  # the last turn never ran
        recs = read_jsonl(o.log_path)
        stops = [r for r in recs if r["type"] == "stop_move"]
        assert len(stops) == 1 and stops[0]["ok"] and stops[0]["stop_path"] == "fallback"
        assert stops[0]["reason"] == "robot_service_lost"
        assert stub_state.read_state(cfg.stub.state_file).command is None
        assert _service(d).pid is None  # the next task's fresh read starts it

        assert read_jsonl(stream_path(Path(o.log_path)))[-1]["type"] == "stream_error"  # the loss ended the stream too

        next_task = d.run_task("turn", source="test")
        assert next_task.outcome == "DONE", next_task.message
        assert [s.outcome for s in next_task.steps] == ["ok"]
        assert _service(d).pid is not None
    finally:
        d.shutdown(0)


def test_failed_stop_with_the_service_alive_ends_the_task(tmp_path, registry, monkeypatch):
    """The stub's StopMove never fails, so both stop results are patched; the step, kill and service are real."""
    monkeypatch.setattr(RobotClient, "stop", lambda _self, _wait_s: StopSent(ret=5, stop_call_ms=1.0))
    monkeypatch.setattr(stop_path, "run_utility", lambda _utility, _env, _cwd: UtilityRun(1, None, "StopMove failed"))
    real_run = Executor.run
    monkeypatch.setattr(Executor, "run", lambda self, *a, **kw: real_run(self, *a, **{**kw, "timeout_s": STOP_AFTER_S}))
    items = [Plan(status="PLAN", steps=[TURN, TURN])]
    d, planner, _ = build(tmp_path, registry, items, stub={"faults": [{"step": 1, "kind": "hang"}]})
    try:
        o = d.run_task("turn", source="test")
        assert o.outcome == "STOP_FAILED" and o.stop_move_failed, o.message
        assert o.llm_calls == 1 and len(planner.calls) == 1
        assert [s.outcome for s in o.steps] == ["timeout"]
        assert _service(d).pid is not None  # the service is alive, so this is no service loss
        stops = [r for r in read_jsonl(o.log_path) if r["type"] == "stop_move"]
        assert [(r["ok"], r["stop_path"], r["service_lost"]) for r in stops] == [(False, "fallback", False)]
    finally:
        d.shutdown(0)


def test_stop_with_no_task_stops_a_moving_robot(tmp_path, registry):
    """Through the service, then through the fallback once the service is dead."""
    d, _, cfg = build(tmp_path, registry, [])
    state_file = cfg.stub.state_file
    try:
        _service(d).start()
        for path in ("service", "fallback"):
            if path == "fallback":
                _kill_service(d)
            stub_state.write_command((0.6, 0.0, 0.0), state_file)  # as after a failed stop
            assert d.request_stop("test") == "idle"
            result = d.stop_robot()
            assert result is not None and (result.ok, result.stop_path) == (True, path), result
            assert stub_state.read_state(state_file).command is None
    finally:
        d.shutdown(0)


def test_service_gone_before_a_step_ends_the_task_without_a_restart(tmp_path, registry):
    """The pre-step read finds the service dead and does not start it; the step never runs."""
    items = [Plan(status="PLAN", steps=[TURN])]
    d, planner, _ = build(tmp_path, registry, items)
    planner.on_call = lambda _call: _kill_service(d)
    try:
        o = d.run_task("turn", source="test")
        assert o.outcome == "ROBOT_SERVICE_LOST" and o.llm_calls == 1 and o.steps == [], o.message
        assert o.message == "Stopped: the robot control service was lost (the fallback stop was confirmed)."
        stops = [r for r in read_jsonl(o.log_path) if r["type"] == "stop_move"]
        assert [(r["reason"], r["stop_path"], r["service_lost"]) for r in stops] == [
            ("robot_service_lost", "fallback", True)
        ]
        assert _service(d).pid is None
    finally:
        d.shutdown(0)


def test_unmet_precondition_replans_and_the_robot_recovers(tmp_path, registry):
    """A walk while sitting is never dispatched; the model is called again, stands the robot up and walks."""
    sit, stand = PlanStep(skill="sit", params={}), PlanStep(skill="stand", params={})
    walk = PlanStep(skill="walk", params={"direction": "forward", "distance_m": 0.3})
    items = [Plan(status="PLAN", steps=[sit, walk]), Plan(status="PLAN", steps=[stand, walk]), Plan(status="DONE")]
    d, planner, _ = build(tmp_path, registry, items)
    try:
        o = d.run_task("sit, then walk", source="test")
    finally:
        d.shutdown(0)
    assert o.outcome == "DONE", o.message
    assert [(s.ref.skill, s.outcome, s.verification) for s in o.steps] == [
        ("sit", "ok", "verified"),
        ("walk", "precondition_failed", None),
        ("stand", "ok", "verified"),
        ("walk", "ok", "verified"),
    ]
    assert o.failures == 1 and o.final_posture == "standing"
    assert "Posture: sitting\nPosition: 0 m forward, 0 m left of" in planner.calls[1]["user"]  # the pre-step read
    assert "Posture: standing\nPosition: 0.3 m forward, 0 m left of" in planner.calls[2]["user"]


@pytest.mark.parametrize(
    ("step", "kind", "outcome", "verdict", "faults", "reasons"),
    [
        (TURN, "fallen", "ok", "failed", ["fallen", "fault_mode"], "the robot fell, the robot is in a fault mode"),
        (TURN, "stuck", "ok", "failed", [], "turned 0 deg of 90 deg"),
        (WALK, "stuck", "ok", "failed", [], "moved 0.00 m of 1.00 m"),
        (TURN, "rejected", "error", None, ["command_rejected"], "the robot rejected the command"),  # faults only
    ],
    ids=["fallen", "stuck_turn", "stuck_walk", "rejected"],
)
def test_robot_fault_fails_the_step_and_replans(tmp_path, registry, step, kind, outcome, verdict, faults, reasons):
    """A fault forces failed; a stuck turn or walk fails its expectation; either abandons the plan and replans."""
    items = [Plan(status="PLAN", steps=[step, DETECT]), Plan(status="DONE")]
    d, planner, _ = build(tmp_path, registry, items, stub={"faults": [{"step": 1, "kind": kind}]})
    try:
        o = d.run_task("turn", source="test")
    finally:
        d.shutdown(0)
    assert o.outcome == "DONE", o.message
    [step] = o.steps
    assert (step.outcome, step.verification, step.faults) == (outcome, verdict, faults)
    [rec] = [r for r in read_jsonl(o.log_path) if r["type"] == "step_result"]
    assert (rec["verification"], rec["faults"]) == (verdict, faults)
    assert o.failures == 1
    assert [r["return_reason"] for r in read_jsonl(o.log_path) if r["type"] == "llm_request"] == ["initial", "failure"]
    user = planner.calls[1]["user"]
    assert "2. detect_object(target=chair) [abandoned]" in user
    assert (f"; verification failed: {reasons}" if verdict else f"; {reasons}\n") in user


def test_service_lost_between_tasks_restarts_at_the_next_task(tmp_path, registry):
    items = [
        Plan(status="PLAN", steps=[TURN]),
        Plan(status="DONE"),
        Plan(status="PLAN", steps=[TURN]),
        Plan(status="DONE"),
    ]
    d, _, _ = build(tmp_path, registry, items)
    try:
        assert d.run_task("turn", source="test").outcome == "DONE"  # opens the control connection
        _kill_service(d)
        o = d.run_task("turn", source="test")
        assert o.outcome == "DONE", o.message
        assert [s.outcome for s in o.steps] == ["ok"]
    finally:
        d.shutdown(0)
