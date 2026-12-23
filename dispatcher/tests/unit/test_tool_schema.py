"""submit_plan tool schema (dispatcher/docs/loop-and-context.md, tests/docs/testing.md)."""

from __future__ import annotations

from typing import get_args

from dispatcher.planning.plan import Plan, PlanStatus, PlanStep
from dispatcher.planning.schema import plan_tool_schema


def schema(horizon):
    return plan_tool_schema(horizon, watched=["turn", "walk"], wakeable=["wait"])


def test_property_names_equal_model_fields():
    """Drift guard between the hand-written schema and the Plan models."""
    s = schema(5)["input_schema"]
    assert set(s["properties"]) == set(Plan.model_fields)
    assert set(s["properties"]["steps"]["items"]["properties"]) == set(PlanStep.model_fields)
    assert s["required"] == ["status", "steps"]
    assert s["properties"]["steps"]["items"]["required"] == ["skill", "params"]


def test_status_enum_derived_from_plan_status():
    """PlanStatus is the single source of the statuses: the model field and the schema enum both follow it."""
    assert Plan.model_fields["status"].annotation == PlanStatus
    assert schema(5)["input_schema"]["properties"]["status"]["enum"] == list(get_args(PlanStatus))


def test_horizon_closed_objects_and_status_enum():
    for h in (1, 3, 7):
        assert schema(h)["input_schema"]["properties"]["steps"]["maxItems"] == h
    t = schema(5)
    assert t["name"] == "submit_plan"
    assert t["input_schema"]["additionalProperties"] is False
    assert t["input_schema"]["properties"]["steps"]["items"]["additionalProperties"] is False
    assert t["input_schema"]["properties"]["status"]["enum"] == ["PLAN", "DONE", "ABORT", "ASK"]


def test_step_options_only_in_a_schema_whose_skills_take_them():
    s = plan_tool_schema(5, watched=[], wakeable=["pause"])["input_schema"]["properties"]
    assert "watch" not in s
    step = s["steps"]["items"]["properties"]
    assert set(step) == {"skill", "params", "wake_on"}
    assert step["wake_on"]["description"].startswith("Optional, pause steps only.")
