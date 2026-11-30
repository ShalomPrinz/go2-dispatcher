"""Plan-level validation, one test per rule (dispatcher/docs/loop-and-context.md, tests/docs/testing.md)."""

from __future__ import annotations

from dispatcher.planning.plan import MAX_WATCH_CLASSES, Plan, PlanStep
from dispatcher.planning.validation import validate_tool_input

H = 5
STEP = {"skill": "walk", "params": {"distance_m": 1.0}}


def v(raw, horizon=H):
    return validate_tool_input(raw, horizon)


def test_valid_plan():
    plan, errors, kind = v({"status": "PLAN", "steps": [STEP, STEP], "replan_after": 1})
    assert errors == [] and kind == "none"
    assert isinstance(plan, Plan) and plan.replan_after == 1 and len(plan.steps) == 2


def test_lowercase_status_accepted():
    plan, errors, kind = v({"status": "done", "steps": [], "message": "ok"})
    assert errors == [] and kind == "none" and plan is not None and plan.status == "DONE"


def test_replan_after_string_rejected_strict():
    plan, errors, kind = v({"status": "PLAN", "steps": [STEP, STEP], "replan_after": "2"})
    assert plan is None and kind == "schema"
    assert len(errors) == 1 and errors[0].startswith("replan_after: ")


def test_plan_with_zero_steps():
    plan, errors, kind = v({"status": "PLAN", "steps": []})
    assert plan is None and kind == "semantic"
    assert errors == ["status PLAN needs at least one step"]


def test_done_with_steps():
    plan, errors, kind = v({"status": "DONE", "steps": [STEP], "message": "x"})
    assert plan is None and kind == "semantic"
    assert errors == ["status DONE must have no steps"]


def test_done_without_message_is_accepted():
    for raw in ({"status": "DONE", "steps": []}, {"status": "DONE", "steps": [], "message": "  "}):
        plan, errors, _ = v(raw)
        assert plan is not None and errors == []


def test_abort_with_blank_message():
    _, errors, kind = v({"status": "ABORT", "steps": [], "message": "   "})
    assert errors == ["status ABORT needs a message"] and kind == "semantic"


def test_ask_needs_a_question_and_no_steps():
    plan, errors, _ = v({"status": "ask", "steps": [], "message": "Which chair?"})
    assert plan is not None and plan.status == "ASK" and errors == []
    _, errors, kind = v({"status": "ASK", "steps": [STEP]})
    assert errors == ["status ASK must have no steps", "status ASK needs a message"] and kind == "semantic"


def test_replan_after_zero():
    _, errors, kind = v({"status": "PLAN", "steps": [STEP, STEP], "replan_after": 0})
    assert errors == ["replan_after must be between 1 and 2"] and kind == "semantic"


def test_replan_after_beyond_steps():
    _, errors, _ = v({"status": "PLAN", "steps": [STEP, STEP], "replan_after": 3})
    assert errors == ["replan_after must be between 1 and 2"]


def test_replan_after_with_done():
    _, errors, kind = v({"status": "DONE", "steps": [], "message": "m", "replan_after": 1})
    assert errors == ["replan_after is only allowed with status PLAN"] and kind == "semantic"


def test_too_many_steps():
    plan, errors, kind = v({"status": "PLAN", "steps": [STEP] * (H + 1)})
    assert plan is None and kind == "horizon"
    assert errors == [f"plan has {H + 1} steps; the maximum is {H}"]


def test_too_many_steps_and_schema_error():
    plan, errors, kind = v({"status": "MAYBE", "steps": [STEP] * (H + 2)})
    assert plan is None and kind == "horizon"
    assert errors[0] == f"plan has {H + 2} steps; the maximum is {H}"
    assert any(e.startswith("status: ") for e in errors[1:])


def test_exactly_horizon_steps_ok():
    plan, errors, _ = v({"status": "PLAN", "steps": [STEP] * H})
    assert plan is not None and errors == []


def test_extra_top_level_key():
    plan, errors, kind = v({"status": "PLAN", "steps": [STEP], "why": "because"})
    assert plan is None and kind == "schema"
    assert errors == ["why: Extra inputs are not permitted"]


def test_missing_params_defaults_to_empty():
    plan, errors, _ = v({"status": "PLAN", "steps": [{"skill": "sit"}]})
    assert errors == [] and plan is not None and plan.steps == [PlanStep(skill="sit", params={})]


def test_nested_error_dotted_loc():
    _, errors, kind = v({"status": "PLAN", "steps": [STEP, {"skill": 3, "params": {}}]})
    assert kind == "schema" and errors[0].startswith("steps.1.skill: ")


def test_non_dict_input():
    plan, errors, kind = v("not a plan")
    assert plan is None and kind == "schema"
    assert len(errors) == 1 and errors[0].startswith("input: ")


def test_plans_never_truncated():
    raw = {"status": "PLAN", "steps": [STEP] * (H + 1)}
    validate_tool_input(raw, H)
    assert len(raw["steps"]) == H + 1


def test_watch_classes_checked_against_coco_and_cut_to_the_limit():
    plan, errors, kind = v({"status": "PLAN", "steps": [STEP], "watch": ["Chair", "window"], "stop_on": ["chairs"]})
    assert plan is None and kind == "semantic"
    assert errors == [
        "stop_on: 'chairs' is not a COCO class; closest: chair, car, scissors",
        "watch: 'window' is not a COCO class",
    ]
    _, errors, _ = v({"status": "DONE", "steps": [], "watch": ["chair"]})
    assert errors == ["watch and stop_on are only allowed with status PLAN"]
    # stop_on first, then watch, distinct, the first MAX_WATCH_CLASSES; never a retry
    stop_on = ["person", "dog", "cat", "chair", "bed", "cup"]
    plan, errors, _ = v({"status": "PLAN", "steps": [STEP], "watch": ["tv", "dog"], "stop_on": stop_on})
    assert errors == [] and plan is not None
    assert (
        plan.watch_targets == ("person", "dog", "cat", "chair", "bed") and len(plan.watch_targets) == MAX_WATCH_CLASSES
    )
    assert plan.watch_dropped == ("cup", "tv")
    assert plan.stop_targets == frozenset(plan.watch_targets)
