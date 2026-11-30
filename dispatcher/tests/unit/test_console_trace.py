"""The observer seam (``publish``) and the CLI console trace (dispatcher/docs/run-log.md, docs/running.md)."""

from __future__ import annotations

import io

import pytest

from dispatcher.context import build_prompt_surface
from dispatcher.dispatcher import Dispatcher
from dispatcher.llm.client import LLMResult
from dispatcher.planning.plan import Plan, PlanStep
from dispatcher.registry import Registry
from dispatcher.runlog.events import Event, LlmError, LlmRequest, LlmResponse, StopRequested
from dispatcher.runlog.sinks import publish
from dispatcher.tests.helpers import (
    BUILTIN_SKILLS_DIR,
    FakeClock,
    FakeExecutor,
    ScriptedPlanner,
    exec_result,
    make_config,
    make_runlog,
)
from dispatcher.transports.console_trace import ConsoleTrace


@pytest.fixture(scope="module")
def registry():
    return Registry.load(BUILTIN_SKILLS_DIR)


class Recorder:
    def __init__(self):
        self.events: list[Event] = []

    def emit(self, event: Event) -> None:
        self.events.append(event)


class Broken:
    def emit(self, event: Event) -> None:
        raise RuntimeError("observer bug")


def test_publish_writes_the_log_then_the_observers_and_swallows_observer_errors():
    event = LlmError(1, "boom")
    log, seen, after = Recorder(), Recorder(), Recorder()
    publish(event, log, [seen, Broken(), after])  # must not raise
    assert log.events == seen.events == after.events == [event]

    seen = Recorder()
    publish(event, None, [seen])  # no file yet: the observers still see it
    assert seen.events == [event]

    with pytest.raises(RuntimeError):  # a log error propagates, and no observer sees the event
        publish(event, Broken(), [seen])
    assert seen.events == [event]


def test_thinking_then_thought_for(registry):
    out, clock = io.StringIO(), FakeClock()
    trace = ConsoleTrace(registry, out, ansi=False, clock=clock.now)
    trace.emit(LlmRequest(1, "initial", None, "user text"))
    clock.advance(5.3)
    res = LLMResult(
        tool_input=None,
        usage={
            "input_tokens": 120,
            "cache_read_input_tokens": 4000,
            "cache_creation_input_tokens": None,  # null counts as 0
            "output_tokens": 30,
        },
        stop_reason="tool_use",
        content=[],
        latency_ms=5300.0,
        total_ms=5300.0,
        attempts=1,
        response_id=None,
        request_id=None,
    )
    trace.emit(LlmResponse(1, res))
    assert out.getvalue() == "Thinking...\nThought for 5.3s · 120 in uncached / 4120 in equiv / 30 out tokens\n"


def test_dispatcher_feeds_the_trace(tmp_path, registry):
    cfg = make_config(tmp_path)
    surface = build_prompt_surface(registry, cfg.loop.planning_horizon)
    walk = PlanStep(skill="walk", params={"direction": "forward", "distance_m": 0.5})
    planner = ScriptedPlanner([Plan(status="PLAN", steps=[walk]), Plan(status="DONE", message="ok")], surface)
    out = io.StringIO()
    d = Dispatcher(
        cfg,
        registry,
        planner,
        FakeExecutor([exec_result()]),
        runlog=make_runlog(cfg, planner),
        clock=FakeClock().now,
        observers=[ConsoleTrace(registry, out, ansi=False)],
    )
    outcome = d.run_task("walk", source="test")
    lines = out.getvalue().splitlines()
    assert sum(ln.startswith("Thinking...") for ln in lines) == 2
    assert "▶ walk(direction=forward, distance_m=0.5)" in lines
    assert any(ln.startswith("✓ walk(") for ln in lines)
    assert lines[-2] == "Plan: DONE: ok"  # the message is not repeated
    assert lines[-1].startswith("DONE · 2 LLM calls · 1 steps run, 0 failed")
    assert outcome.log_path  # the run log is still written


def test_observer_hears_stop_only_after_the_kill(tmp_path, registry):
    cfg = make_config(tmp_path)
    surface = build_prompt_surface(registry, cfg.loop.planning_horizon)
    walk = PlanStep(skill="walk", params={"direction": "forward", "distance_m": 0.5})
    planner = ScriptedPlanner([Plan(status="PLAN", steps=[walk])], surface)
    kills_seen: list[int] = []

    class Observer:
        def emit(self, event: Event) -> None:
            if isinstance(event, StopRequested):
                kills_seen.append(len(executor.kills))

    def step(call):
        d.request_stop("test")
        return exec_result()

    executor = FakeExecutor([step])
    d = Dispatcher(
        cfg,
        registry,
        planner,
        executor,
        runlog=make_runlog(cfg, planner),
        clock=FakeClock().now,
        observers=[Observer()],
    )
    assert d.run_task("walk", source="test").outcome == "STOPPED"
    assert kills_seen == [1]


def test_message_not_on_a_plan_line_is_printed_before_the_summary(tmp_path, registry):
    cfg = make_config(tmp_path)
    surface = build_prompt_surface(registry, cfg.loop.planning_horizon)
    walk = PlanStep(skill="walk", params={"direction": "forward", "distance_m": 0.5})
    planner = ScriptedPlanner([Plan(status="PLAN", steps=[walk])], surface)

    def step(call):
        d.request_stop("test")
        return exec_result()

    out = io.StringIO()
    d = Dispatcher(
        cfg,
        registry,
        planner,
        FakeExecutor([step]),
        runlog=make_runlog(cfg, planner),
        clock=FakeClock().now,
        observers=[ConsoleTrace(registry, out, ansi=False)],
    )
    outcome = d.run_task("walk", source="test")
    lines = out.getvalue().splitlines()
    assert outcome.outcome == "STOPPED" and outcome.message
    assert lines[-2] == outcome.message
    assert lines[-1].startswith("STOPPED · ")
