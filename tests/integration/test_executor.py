"""Executor and its parts on real subprocesses with the stub backend (docs/safety.md, tests/docs/testing.md)."""

from __future__ import annotations

import dataclasses
import os
import signal
import threading
import time

import pytest

from contract.env import vision_socket_path
from dispatcher.app import build_executor, read_robot_state
from dispatcher.execution import process
from dispatcher.registry import Registry, SkillDescriptor
from dispatcher.tests.helpers import BUILTIN_SKILLS_DIR, make_config
from services.backend import stub_state
from tests.helpers import REPO_ROOT
from tests.integration.env_dump import POLICY as ENV_DUMP_POLICY

pytestmark = pytest.mark.integration

TURN = {"direction": "left", "angle_deg": 30}
LONG_WALK = {"direction": "forward", "distance_m": 1.0}  # 4.4 s at time scale 1
STOP_AFTER_S = 1.0  # the walk is moving by then
DETECT = {"target": "chair"}
LONG_TIMEOUT_S = 20.0
LONG_REMAINING_S = 60.0


@pytest.fixture
def cfg(tmp_path):
    return make_config(tmp_path)


@pytest.fixture
def executor(cfg):
    ex = build_executor(cfg, REPO_ROOT)
    yield ex
    ex.close()  # stops a vision service a test started


@pytest.fixture(scope="module")
def registry():
    return Registry.load(BUILTIN_SKILLS_DIR)


def run(
    executor,
    registry,
    skill="turn",
    params=TURN,
    *,
    fault=None,
    timeout_s=LONG_TIMEOUT_S,
    remaining_task_s=LONG_REMAINING_S,
    stop_event=None,
):
    executor.start_robot()
    return executor.run(
        registry.get(skill),
        params,
        fault=fault,
        timeout_s=timeout_s,
        remaining_task_s=remaining_task_s,
        stop_event=stop_event or threading.Event(),
    )


def assert_group_gone(pid):
    with pytest.raises(ProcessLookupError):
        os.killpg(pid, 0)


def test_ok(executor, registry):
    res = run(executor, registry)
    assert res.outcome == "ok", res
    assert res.response is not None and res.response.skill == "turn"
    assert res.process is not None and res.process.exit_code == 0 and res.process.pid and res.duration_ms > 0
    assert res.stop_move is None and res.error_code is None


class FailingRead:
    """A pipe whose ``read`` fails, as on a broken pipe; closing it closes the real pipe."""

    def __init__(self, pipe):
        self.pipe = pipe

    def read(self, _size):
        raise OSError("read failed")

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.pipe.close()


def record_popen(monkeypatch, wrap=None):
    """Record the pipes of each process spawned; ``wrap`` replaces each before the readers get it."""
    pipes = []
    spawn = process.spawn

    def recording(*args):
        proc = spawn(*args)
        pipes.append((proc.stdout, proc.stderr))
        if wrap is not None:
            proc.stdout, proc.stderr = wrap(proc.stdout), wrap(proc.stderr)
        return proc

    monkeypatch.setattr(process, "spawn", recording)
    return pipes


def test_run_closes_both_pipes_at_eof(executor, registry, monkeypatch):
    pipes = record_popen(monkeypatch)
    assert run(executor, registry).outcome == "ok"
    [(stdout, stderr)] = pipes
    assert stdout.closed and stderr.closed  # the reader threads have ended: run joined them


def test_run_closes_both_pipes_when_the_read_fails(executor, registry, monkeypatch):
    pipes = record_popen(monkeypatch, wrap=FailingRead)
    assert run(executor, registry).outcome == "malformed"  # nothing was read
    [(stdout, stderr)] = pipes
    assert stdout.closed and stderr.closed


def test_fault_error(executor, registry):
    res = run(executor, registry, fault="error")
    assert res.outcome == "error"
    assert res.error_code == "sdk_error" and res.error_message
    assert res.process is not None and res.process.exit_code == 1 and res.stop_move is None


def test_fault_crash(executor, registry):
    res = run(executor, registry, fault="crash")
    assert res.outcome == "malformed" and res.process is not None and res.process.exit_code == 139
    assert res.error_code == "malformed"
    assert res.error_message == "skill process exited with code 139 without a valid response"
    assert res.response is None


def test_fault_garbage(executor, registry):
    res = run(executor, registry, fault="garbage")
    assert res.outcome == "malformed" and res.error_code == "malformed"
    assert res.process is not None and res.process.exit_code == 0 and res.response is None


def test_wrong_skill_name_is_malformed(executor, registry):
    d = registry.get("turn")
    other = dataclasses.replace(d, name="walk")
    executor.start_robot()
    res = executor.run(
        other,
        TURN,
        fault=None,
        timeout_s=LONG_TIMEOUT_S,
        remaining_task_s=LONG_REMAINING_S,
        stop_event=threading.Event(),
    )
    assert res.outcome == "malformed"


def test_hang_timeout(executor, registry):
    t0 = time.monotonic()
    res = run(executor, registry, fault="hang", timeout_s=1.0)
    assert time.monotonic() - t0 < 1.0 + 5.0
    assert res.outcome == "timeout" and res.interrupt_cause is None
    assert res.error_code == "timeout" and res.error_message == "killed after 1s timeout"
    assert_group_gone(res.process.pid)
    assert res.stop_move is not None and res.stop_move.ok
    assert res.stop_move.reason == "step_timeout" and res.stop_move.stop_path == "service"
    assert res.stop_move.state_after.posture == "standing"


def kill_when_running(executor, cause):
    """Retry kill_current until it lands, which proves the skill was running; the deadline guards a hang."""
    killed: list[bool] = []

    def retry():
        deadline = time.monotonic() + LONG_TIMEOUT_S
        while time.monotonic() < deadline:
            if executor.kill_current(cause):
                killed.append(True)
                return
            time.sleep(0.01)
        killed.append(False)

    thread = threading.Thread(target=retry, daemon=True)
    thread.start()
    return thread, killed


def test_kill_current_operator(executor, registry):
    assert executor.kill_current("operator") is False  # nothing running
    killer, killed = kill_when_running(executor, "operator")
    res = run(executor, registry, fault="hang")
    killer.join()
    assert killed == [True]
    assert res.outcome == "interrupted" and res.interrupt_cause == "operator"
    assert res.error_code == "stopped_by_operator" and res.error_message == "stopped by operator"
    assert res.stop_move is not None and res.stop_move.reason == "operator"
    assert_group_gone(res.process.pid)
    assert executor.kill_current("operator") is False


def test_stop_event_operator(executor, registry):
    ev = threading.Event()
    threading.Timer(0.3, ev.set).start()
    res = run(executor, registry, fault="hang", stop_event=ev)
    assert res.outcome == "interrupted" and res.interrupt_cause == "operator"
    assert res.stop_move is not None


def test_task_time_limit(executor, registry):
    res = run(executor, registry, fault="hang", remaining_task_s=0.5)
    assert res.outcome == "interrupted" and res.interrupt_cause == "task_time_limit"
    assert res.error_code == "task_time_limit"
    assert res.error_message == "task time limit reached"
    assert res.stop_move is not None and res.stop_move.reason == "task_time_limit"


def test_shutdown_cause(executor, registry):
    killer, killed = kill_when_running(executor, "shutdown")
    res = run(executor, registry, fault="hang")
    killer.join()
    assert killed == [True]
    assert res.outcome == "interrupted" and res.interrupt_cause == "shutdown"
    assert res.error_code == "shutdown" and res.error_message == "dispatcher shutting down"


def test_child_env_has_no_secrets(executor, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-secret")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "tg-secret")
    monkeypatch.setenv("GO2_STUB_FAULT", "crash")  # must not leak either
    desc = SkillDescriptor(
        name="env_dump",
        entrypoint="tests.integration.env_dump",
        description="dump env keys",
        params={},
        sections=(),
        policy=ENV_DUMP_POLICY,
    )
    executor.start_robot()
    res = executor.run(
        desc, {}, fault=None, timeout_s=LONG_TIMEOUT_S, remaining_task_s=LONG_REMAINING_S, stop_event=threading.Event()
    )
    assert res.outcome == "ok", res
    keys = res.response.observations["env_keys"]
    assert "ANTHROPIC_API_KEY" not in keys and "TELEGRAM_BOT_TOKEN" not in keys
    assert "GO2_STUB_FAULT" not in keys
    for k in ("PYTHONUNBUFFERED", "GO2_BACKEND", "GO2_PARENT_PID", "GO2_STUB_STATE_FILE"):
        assert k in keys


def test_read_robot_state(cfg):
    stub_state.write_posture("sitting", cfg.stub.state_file)
    state = read_robot_state(cfg)
    assert state is not None and state.backend == "stub" and state.posture == "sitting"
    stub_state.write_posture("standing", cfg.stub.state_file)
    state = read_robot_state(cfg)
    assert state is not None and state.posture == "standing"


def test_killed_walk_stops_through_the_service(tmp_path, registry):
    """A kill mid-walk sends the service's stop with the kill; the sim command is cleared (docs/safety.md)."""
    cfg = make_config(tmp_path, stub={"time_scale": 1.0})  # a walk that is still moving at the kill
    executor = build_executor(cfg, REPO_ROOT)
    stop_event = threading.Event()
    threading.Timer(STOP_AFTER_S, stop_event.set).start()
    try:
        res = run(executor, registry, "walk", LONG_WALK, stop_event=stop_event)
    finally:
        executor.close()
    assert res.outcome == "interrupted" and not res.service_lost
    smr = res.stop_move
    assert (
        smr is not None
        and smr.ok
        and smr.stop_path == "service"
        and smr.stop_call_ms is not None
        and not smr.service_lost
    )
    assert smr.kill_to_stop_ms is not None and smr.kill_to_stop_ms < 1000.0
    assert stub_state.read_state(cfg.stub.state_file).command is None


def test_service_hang_falls_back(executor, registry, cfg):
    """A hung service misses its ping: the service and the skill are killed and the fallback stop runs."""
    t0 = time.monotonic()
    res = run(executor, registry, "walk", LONG_WALK, fault="service_hang")
    assert time.monotonic() - t0 < 5.0  # well before the skill's own reply wait ends
    assert res.service_lost and res.outcome == "error" and res.error_code == "robot_service_lost"
    smr = res.stop_move
    assert smr is not None and smr.ok and smr.stop_path == "fallback" and smr.service_error and smr.service_lost
    assert executor.robot.pid is None  # killed; only the next task's state read starts it again
    assert stub_state.read_state(cfg.stub.state_file).command is None
    assert executor.fresh_state().backend == "stub"


def test_failed_service_stop_after_a_walk_runs_the_fallback(executor, registry, cfg):
    """stop_error: the service's own StopMove ending the walk fails; the disarm reports it, the service is kept."""
    stub_state.write_posture("standing", cfg.stub.state_file)
    res = run(executor, registry, "walk", {"direction": "forward", "distance_m": 0.1}, fault="stop_error")
    assert (res.outcome, res.error_code, res.service_lost) == ("error", "sdk_error", False)
    smr = res.stop_move
    assert smr is not None and smr.ok and smr.reason == "service_stop_failed" and smr.stop_path == "fallback"
    assert smr.service_error is not None and smr.service_error.startswith("StopMove returned 99 (")
    assert smr.stop_call_ms is not None and not smr.service_lost and smr.kill_to_stop_ms is None
    assert executor.robot.pid is not None  # the service answered, so it is kept
    assert stub_state.read_state(cfg.stub.state_file).command is None


def test_robot_fault_reaches_only_its_step(executor, registry, cfg):
    """stuck goes in the fault file for its step's arm; the next step is armed clean and turns."""
    stub_state.write_posture("standing", cfg.stub.state_file)
    stuck = run(executor, registry, fault="stuck")
    clean = run(executor, registry)
    assert stuck.outcome == "ok" and stuck.response is not None and stuck.response.observations["turned_deg"] == 0.0
    assert clean.outcome == "ok" and clean.response is not None and clean.response.observations["turned_deg"] > 20.0


def test_step_does_not_start_a_dead_service(executor, registry):
    """A step never starts the service: it cannot be armed, so it counts as a loss and never runs."""
    res = executor.run(
        registry.get("turn"),
        TURN,
        fault=None,
        timeout_s=LONG_TIMEOUT_S,
        remaining_task_s=LONG_REMAINING_S,
        stop_event=threading.Event(),
    )
    assert res.service_lost and res.outcome == "error" and res.process is None
    assert res.stop_move is not None and res.stop_move.ok and res.stop_move.stop_path == "fallback"
    assert executor.robot.pid is None


def test_stop_move_without_service_falls_back(executor):
    res = executor.stop_move(reason="internal_error")
    assert res.ok and res.reason == "internal_error" and res.exit_code == 0
    assert res.stop_path == "fallback"
    assert res.response.skill == "stop_move"
    assert executor.kill_current("operator") is False  # never registered as current


def test_stop_move_never_raises(executor, monkeypatch):
    def boom(*a, **k):
        raise OSError("cannot spawn")

    monkeypatch.setattr(process, "spawn", boom)
    smr = executor.stop_move("internal_error")
    assert smr.ok is False and smr.reason == "internal_error"
    assert "OSError: cannot spawn" in smr.stderr_tail


def test_vision_service_started_restarted_and_stopped(executor, registry):
    """The executor waits for the service before detect_object, restarts it once it died, and stops it on close."""
    executor.vision.start()
    assert run(executor, registry, "detect_object", DETECT).outcome == "ok"
    first = executor.vision.pid
    assert first is not None
    os.kill(first, signal.SIGKILL)  # dies between steps
    deadline = time.monotonic() + LONG_TIMEOUT_S
    while executor.vision.pid is not None and time.monotonic() < deadline:
        time.sleep(0.01)
    res = run(executor, registry, "detect_object", DETECT)
    assert res.outcome == "ok", res
    second = executor.vision.pid
    assert second is not None and second != first
    executor.close()
    assert executor.vision.pid is None
    with pytest.raises(ProcessLookupError):
        os.kill(second, 0)
    assert not os.path.exists(vision_socket_path(os.getpid()))


def test_watch_starts_the_vision_service_and_answers_every_class(executor):
    """One request for all classes, in the plan's order; the stub world decides what is seen."""
    res = executor.watch(["person", "chair"], remaining_task_s=LONG_REMAINING_S, stop_event=threading.Event())
    assert res.error is None, res
    assert res.seen is not None and list(res.seen) == ["person", "chair"]
    assert res.duration_ms > 0
