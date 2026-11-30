"""Merging a reply's tool calls into one plan, and param coercion (dispatcher/docs/llm.md, tests/docs/testing.md)."""

from __future__ import annotations

import pytest

from dispatcher import prompts
from dispatcher.models import ToolCall
from dispatcher.planning.schema import TOOL_NAME
from dispatcher.planning.validation import PlanCheck, check_reply
from dispatcher.registry import Registry
from dispatcher.tests.helpers import BUILTIN_SKILLS_DIR

H = 5
TURN = {"direction": "left", "angle_deg": 90}
WALK = {"direction": "forward", "distance_m": 0.5}


@pytest.fixture(scope="module")
def registry() -> Registry:
    return Registry.load(BUILTIN_SKILLS_DIR)


def check(registry: Registry, *calls: tuple[str, object], horizon: int = H) -> PlanCheck:
    return check_reply([ToolCall(name=n, input=i) for n, i in calls], cut_off=False, horizon=horizon, registry=registry)


def submit(status="PLAN", steps=(), **extra):
    return TOOL_NAME, {"status": status, "steps": list(steps), **extra}


def test_skill_calls_only_are_a_plan(registry):
    c = check(registry, ("turn", TURN), ("walk", WALK))
    assert c.plan is not None and c.plan_path == "skill_calls" and c.dropped == []
    assert (c.plan.status, c.plan.replan_after, c.plan.message) == ("PLAN", None, None)
    assert [(s.skill, s.params) for s in c.plan.steps] == [("turn", TURN), ("walk", WALK)]


def test_mixed_reply_shifts_replan_after(registry):
    c = check(registry, ("turn", TURN), submit(steps=[{"skill": "walk", "params": WALK}] * 2, replan_after=1))
    assert c.plan is not None and c.plan_path == "mixed"
    assert [s.skill for s in c.plan.steps] == ["turn", "walk", "walk"] and c.plan.replan_after == 2


def test_final_status_drops_the_skill_calls_before_it(registry):
    c = check(registry, ("turn", TURN), submit("DONE", message="done"))
    assert c.plan is not None and c.plan.status == "DONE" and c.plan_path == "submit_plan"
    assert [(d.call, d.name, d.reason) for d in c.dropped] == [(1, "turn", "final_status")]


def test_calls_after_submit_plan_are_dropped(registry):
    c = check(registry, submit(steps=[{"skill": "walk", "params": WALK}]), ("turn", TURN), ("fly", {}))
    assert c.plan is not None and [s.skill for s in c.plan.steps] == ["walk"]
    assert [(d.call, d.name, d.reason) for d in c.dropped] == [
        (2, "turn", "after_submit_plan"),
        (3, "fly", "after_submit_plan"),
    ]


def test_unknown_tool_name_is_a_schema_rejection(registry):
    c = check(registry, ("turn", TURN), ("turn_left", {"angle_deg": 90}))
    assert c.plan is None and c.rejection_kind == "schema"
    assert c.errors == [prompts.ERR_UNKNOWN_TOOL.format(name="turn_left")]
    # the horizon applies to the merged sequence
    c = check(registry, *[("turn", TURN)] * 3, submit(steps=[{"skill": "walk", "params": WALK}] * 3))
    assert c.rejection_kind == "horizon" and c.errors[0] == prompts.HORIZON_EXCEEDED.format(n=6, horizon=H)


def test_coercion_is_logged_in_both_paths(registry):
    c = check(
        registry,
        ("turn", {"direction": " left ", "angle_deg": "90"}),
        submit(steps=[{"skill": "walk", "params": {"direction": "forward", "distance_m": "0.5"}}]),
    )
    assert c.plan is not None and [s.params for s in c.plan.steps] == [TURN, WALK]
    assert [(x.step, x.skill, x.param, x.raw, x.value) for x in c.coercions] == [
        (1, "turn", "direction", " left ", "left"),
        (1, "turn", "angle_deg", "90", 90),
        (2, "walk", "distance_m", "0.5", 0.5),
    ]
    for bad in ("ninety", "1" * 5000):  # left for the bounds check; 5000 digits is over the int-string limit
        c = check(registry, ("turn", {"direction": "left", "angle_deg": bad}))
        assert c.plan is not None and c.coercions == [] and c.plan.steps[0].params["angle_deg"] == bad
