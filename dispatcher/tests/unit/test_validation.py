"""Plan-level validation, one test per rule (dispatcher/docs/loop-and-context.md, tests/docs/testing.md)."""

from __future__ import annotations

from dataclasses import replace

from dispatcher.planning.plan import MAX_WATCH_CLASSES, Plan, PlanStep
from dispatcher.planning.validation import validate_tool_input
from dispatcher.registry import Registry
from dispatcher.tests.helpers import BUILTIN_SKILLS_DIR

H = 5
REGISTRY = Registry.load(BUILTIN_SKILLS_DIR)
WATCHED = REGISTRY.watched()
STEP = {"skill": "walk", "params": {"distance_m": 1.0}}


def v(raw, horizon=H, registry=REGISTRY):
    return validate_tool_input(raw, horizon, registry)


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
    validate_tool_input(raw, H, REGISTRY)
    assert len(raw["steps"]) == H + 1


def test_watch_and_stop_on_classes_checked_and_cut_to_the_limit():
    detect = {"skill": "detect_object", "params": {"target": "cup"}, "stop_on": [{"class": "cup"}]}
    walk = {**STEP, "stop_on": [{"class": "Chairs", "within_m": 1}]}
    plan, errors, kind = v({"status": "PLAN", "steps": [walk, detect], "watch": ["Chair", "window"]})
    assert plan is None and kind == "semantic"
    assert errors == [
        "step 1 stop_on: 'chairs' is not a COCO class; closest: chair, car, scissors",
        "step 2 (detect_object): stop_on is only allowed on turn and walk steps",
        "watch: 'window' is not a COCO class",
    ]
    _, errors, _ = v({"status": "DONE", "steps": [], "watch": ["chair"]})
    assert errors == ["watch is only allowed with status PLAN"]
    _, errors, kind = v({"status": "PLAN", "steps": [{**STEP, "stop_on": [{"class": "cup", "within_m": 0}]}]})
    assert kind == "schema" and errors[0].startswith("steps.0.stop_on.0.within_m: ")
    # the step's stop_on first, then watch, distinct, the first MAX_WATCH_CLASSES; never a retry
    stop_on = [{"class": c} for c in ("person", "dog", "cat", "chair", "bed", "cup")]
    raw = {"status": "PLAN", "steps": [{**STEP, "stop_on": stop_on}, STEP], "watch": ["tv", "dog"]}
    plan, errors, _ = v(raw)
    assert errors == [] and plan is not None
    first = plan.watch_set(1, WATCHED)
    assert first.targets == ("person", "dog", "cat", "chair", "bed") and len(first.targets) == MAX_WATCH_CLASSES
    assert [e.name for e in first.stops] == list(first.targets)
    assert plan.watch_set(2, WATCHED).targets == ("tv", "dog") and plan.watch_set(2, WATCHED).stops == ()
    assert plan.watch_dropped(WATCHED) == [{"step": 1, "classes": ["cup", "tv"]}]


def test_wake_on_only_on_wait_steps_with_coco_classes_cut_to_the_limit():
    wake = [{"class": c} for c in ("person", "dog", "cat", "chair", "bed", "cup", "dogs")]
    _, errors, kind = v(
        {"status": "PLAN", "steps": [{**STEP, "wake_on": [{"class": "dog"}]}, {"skill": "wait", "wake_on": wake}]}
    )
    assert kind == "semantic"
    assert errors == [
        "step 1 (walk): wake_on is only allowed on wait steps",
        "step 2 wake_on: 'dogs' is not a COCO class; closest: dog, hot dog",
    ]
    plan, errors, _ = v({"status": "PLAN", "steps": [{"skill": "wait", "wake_on": wake[:6]}]})
    assert errors == [] and plan is not None and plan.watch_set(1, WATCHED).targets == ()
    assert [e.name for e in plan.steps[0].wakes()] == ["person", "dog", "cat", "chair", "bed"]
    assert plan.watch_dropped(WATCHED) == [{"step": 1, "classes": ["cup"]}]


def test_step_options_follow_the_declarations_not_the_names():
    """The same skills under other declarations: turn is no longer watched, stretch is, and nothing is wakeable."""
    skills = {
        n: replace(REGISTRY[n], watched=n in ("walk", "stretch", "sit"), wakeable=False) for n in REGISTRY.names()
    }
    reg = Registry(skills)
    chair = [{"class": "chair"}]
    steps = [{"skill": s, "stop_on": chair} for s in ("stretch", "turn")] + [{"skill": "wait", "wake_on": chair}]
    _, errors, _ = v({"status": "PLAN", "steps": steps}, registry=reg)
    assert errors == [
        "step 2 (turn): stop_on is only allowed on sit, stretch and walk steps",
        "step 3 (wait): no skill takes wake_on",
    ]
    plan, errors, _ = v({"status": "PLAN", "steps": [steps[0], {"skill": "turn"}], "watch": ["tv"]}, registry=reg)
    assert errors == [] and plan is not None
    assert [plan.watch_set(i, reg.watched()).targets for i in (1, 2)] == [("chair", "tv"), ()]
