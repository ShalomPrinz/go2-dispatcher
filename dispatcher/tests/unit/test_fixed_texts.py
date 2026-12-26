"""The fixed texts of prompts.py, operator_messages.py and transports/texts.py as one golden file, plus
completeness checks (dispatcher/docs/loop-and-context.md, skills/docs/skills.md, tests/docs/testing.md)."""

from __future__ import annotations

import typing
from dataclasses import replace

import pytest

from dispatcher import operator_messages, prompts
from dispatcher.models import PreconditionFailure, RobotState, StepRef, StepResult, TaskOutcomeCode
from dispatcher.planning.plan import MAX_WATCH_CLASSES
from dispatcher.transports import texts
from tests.helpers import REPO_ROOT

# Model, operator and transport texts, in this order (dispatcher/docs/loop-and-context.md)
MODULES = (prompts, operator_messages, texts)
GOLDEN = REPO_ROOT / "dispatcher" / "tests" / "golden" / "fixed_texts.txt"
ALL_OUTCOMES = typing.get_args(TaskOutcomeCode)

FACTS = operator_messages.OutcomeFacts(
    run_id="abc123",
    time_limit_s=300.0,
    max_llm_calls=20,
    failures=3,
    last_failure=StepResult(
        ref=StepRef(call_index=1, plan_step=1, skill="walk", params={}),
        outcome="error",
        error_message="Move returned 3104",
    ),
    detail="overloaded",
    exception_type="KeyError",
    precondition=PreconditionFailure(
        ref=StepRef(call_index=1, plan_step=2, skill="walk", params={}),
        requires=["standing"],
        state=RobotState(t=0.0, backend="stub", posture="sitting"),
    ),
)
OUTCOME_FACTS = {
    code: replace(FACTS, message={"DONE": "Walked 1 m.", "ABORTED": "Which chair?", "ASKED": "Which chair?"}.get(code))
    for code in ALL_OUTCOMES
}

NOTICE_ARGS = {
    "initial": {},
    "plan_complete": {},
    "checkpoint": {"n": 2},
    "failure": {"n": 2, "skill": "walk", "outcome": "error", "f": 1, "max_failures": 3},
    "watch_hit": {"n": 2, "skill": "turn", "hits": "chair at 0.9 m (within_m 1)"},
}

# Texts already rendered through a function or a labelled part above.
RENDERED_ABOVE = {
    *("OPERATOR_MESSAGES", "STOP_MOVE_WARNING", "MOTION_BUDGET_MESSAGE", "REJECTION_HEADER", "REJECTION_FOOTER"),
    *("BUSY", "STOPPING", "NOTHING_RUNNING", "WORKING", "EMPTY_TASK", "HELP", "SYSTEM_TEMPLATE", "SKILLS_HEADER"),
    *("WATCH_RULES", "WAKE_RULE", "SEARCH_RULE"),
}
TEXT_ARGS: dict[str, dict[str, object]] = {
    "OMITTED_ENTRIES": {"n": 3},
    "PREVIOUS_TASK_TEMPLATE": {"task": "sit", "outcome": "DONE", "message": "Sitting.", "last_step": "sit: ok"},
    "POSTURE_TEMPLATE": {"posture": "standing"},
    "POSITION_TEMPLATE": {
        **{"along": "1.2", "ahead": "forward", "across": "0.4", "side": "left"},
        **{"turned": 90, "turn_side": "left"},
    },
    "OBSTACLES_TEMPLATE": {"front": 1.2, "left": 0.6, "right": "no reading"},
    "BUDGET_TEMPLATE": {
        **{"travel_used": 0.5, "travel_max": 5.0, "rotation_used": 90, "rotation_max": 720},
        **{"failures": 1, "max_failures": 3, "calls_made": 2, "max_llm_calls": 20},
    },
    "ERR_UNKNOWN_TOOL": {"name": "turn_left"},
    "HORIZON_EXCEEDED": {"n": 7, "horizon": 5},
    "STATUS_NO_STEPS": {"status": "DONE"},
    "STATUS_NEEDS_MESSAGE": {"status": "ABORT"},
    "REPLAN_OUT_OF_RANGE": {"n": 3},
    "UNKNOWN_CLASS": {"key": "watch", "name": "wall"},
    "UNKNOWN_CLASS_SUGGEST": {"key": "step 2 stop_on", "name": "chairs", "close": "chair"},
    "WATCH_LINE": {"items": "chair 12° 1.8 m; person not seen"},
    "WATCH_SEEN": {"target": "chair", "angle": 12, "distance": 1.8},
    "WATCH_SEEN_NO_DISTANCE": {"target": "chair", "angle": -30},
    "WATCH_NOT_SEEN": {"target": "person"},
    "OPTION_SKILLS_ONLY": {"n": 2, "skill": "detect_object", "option": "stop_on", "skills": "turn and walk"},
    "OPTION_NO_SKILL": {"n": 2, "skill": "spin", "option": "wake_on"},
    "STOP_ON_KEY": {"n": 2},
    "WAKE_ON_KEY": {"n": 2},
    "STOP_HIT": {"target": "chair", "distance": 1.8},
    "STOP_HIT_WITHIN": {"target": "chair", "distance": 0.9, "within_m": 1},
    "STOP_HIT_NO_DISTANCE": {"target": "chair"},
    "CALL_STOP_ON": {"items": "chair within 1 m, tv"},
    "CALL_WAKE_ON": {"items": "person within 2 m"},
    "STOP_ON_WITHIN": {"target": "chair", "within_m": 1},
    "UNKNOWN_SKILL": {"skill": "fly", "available": "walk, turn"},
    "UNKNOWN_PARAM": {"param": "speed", "skill": "walk"},
    "MISSING_PARAM": {"param": "distance_m", "skill": "walk"},
    "PARAM_WRONG_TYPE": {"param": "distance_m", "skill": "walk", "expected": "a finite number", "value": "'far'"},
    "EXPECTED_ENUM": {"values": "['left', 'right']"},
    "PARAM_VALUE": {"param": "distance_m", "skill": "walk", "value": 9.0},
    "PARAM_OUTSIDE_RANGE": {"where": "<where>", "lo": -3.0, "hi": 3.0},
    "PARAM_BELOW_MIN": {"where": "<where>", "lo": 0.1},
    "PARAM_ABOVE_MAX": {"where": "<where>", "hi": 3.0},
    "MALFORMED_RESPONSE": {"rc": 1},
    "KILL_STEP_TIMEOUT": {"timeout_s": 30.0},
    "STEPS_LINE": {"run": 3, "failed": 1},
    "OMITTED_LINES": {"n": 4},
    "TELEGRAM_LAST_FAILURE": {"skill": "walk", "reason": "failed: the robot refused the move"},
    "STEP_REASON_FALLBACK": {"code": "blocked"},
    "STEP_REASON_FAULTS": {"faults": "the robot fell"},
    "STEP_REASON_WITH_FAULTS": {"reason": "timed out", "faults": "the robot fell"},
    "VERIFICATION_FAILED_DETAIL": {"reasons": "the robot fell"},
    "POSITION_DELTA_MISSED": {"moved": 0.42, "expected": 1.0},
    "YAW_DELTA_MISSED": {"turned": 61, "expected": 90},
    "PROGRESS_PLAN_MESSAGE": {"message": "Turning first."},
    "PROGRESS_PLAN_STEP": {"i": 1, "call": "turn(direction=left, angle_deg=90)"},
    "PROGRESS_PLAN_DONE": {"message": "Turned left."},
    "PROGRESS_PLAN_ABORT": {"message": "Which chair?"},
    "PROGRESS_PLAN_ASK": {"message": "Which chair?"},
    "PROGRESS_PLAN_MALFORMED": {"then": "asking again"},
    "PROGRESS_PLAN_OVER_BUDGET": {"then": "giving up"},
    "PROGRESS_STEP_RUNNING": {"call": "turn(direction=left, angle_deg=90)"},
    "PROGRESS_STEP_OK": {"step": "turn(direction=left, angle_deg=90) -&gt; ok"},
    "PROGRESS_STEP_FAILED": {"call": "walk(distance_m=1)", "reason": "failed: the robot refused the move"},
    "PROGRESS_DURATION": {"seconds": 0.3},
    "PROGRESS_STOP_REQUESTED": {"source": "telegram"},
    "PROGRESS_STOP_MOVE_SENT": {"seconds": 0.2},
    "PROGRESS_STOP_MOVE_FAILED": {"seconds": 12.0},
}


def render_fixed_texts() -> str:
    """Every fixed text from ``MODULES``, rendered with example arguments and labelled."""
    parts: list[tuple[str, str]] = []
    for code in ALL_OUTCOMES:
        parts.append((f"operator_message {code}", operator_messages.operator_message(code, OUTCOME_FACTS[code])))
        parts.append(
            (
                f"operator_message {code} stop_move_failed",
                operator_messages.operator_message(code, OUTCOME_FACTS[code], stop_move_failed=True),
            )
        )
    for reason in prompts.NOTICES:
        parts.append((f"notice {reason}", prompts.notice(reason, **NOTICE_ARGS[reason])))
    parts.append(
        ("motion budget message", prompts.MOTION_BUDGET_MESSAGE.format(need=1.5, unit="m", kind="travel", left=0.5))
    )
    parts.append(("rejection_section", prompts.rejection_section(["a bad\nthing", "b"])))
    for code, template in texts.TELEGRAM_OUTCOMES.items():
        parts.append((f"TELEGRAM_OUTCOMES {code}", template.format(message="Walked 1 m.", n=3, run_id="abc123")))
    for key, reason in texts.STEP_REASONS.items():
        parts.append((f"STEP_REASONS {key}", reason))
    for fault, fault_text in prompts.FAULT_TEXTS.items():
        parts.append((f"FAULT_TEXTS {fault}", fault_text))
    for name in ("BUSY", "STOPPING", "NOTHING_RUNNING", "WORKING", "EMPTY_TASK"):
        parts.append((name, getattr(texts, name)))
    parts.append(('help_text("stub")', texts.help_text("stub")))
    blocks = prompts.system_blocks(5, MAX_WATCH_CLASSES, "<catalog>", watched=["turn", "walk"], wakeable=["wait"])
    for i, block in enumerate(blocks):
        parts.append((f"system_blocks(5) block {i}", block))
    for module, name in ((m, n) for m in MODULES for n in m.__all__):
        value = getattr(module, name)
        if isinstance(value, str) and name not in RENDERED_ABOVE:
            text = value.format(**TEXT_ARGS.get(name, {}))
            parts.append((f"{name} (repr)", repr(text)) if text != text.strip() else (name, text))
    return "\n\n".join(f"=== {label} ===\n{text}" for label, text in parts) + "\n"


def test_fixed_texts_match_golden(update_golden):
    # Guard: render_fixed_texts() reaches str constants via __all__ and only the containers it loops over.
    containers = {
        prompts: {"NOTICES", "FAULT_TEXTS"},
        operator_messages: {"OPERATOR_MESSAGES"},
        texts: {"TELEGRAM_OUTCOMES", "STEP_REASONS"},
    }
    for module in MODULES:
        public = {n: v for n, v in vars(module).items() if not n.startswith("_")}
        assert {n for n, v in public.items() if isinstance(v, str)} <= set(module.__all__), module.__name__
        assert {n for n, v in public.items() if isinstance(v, (dict, list, tuple))} == containers[module]
    text = render_fixed_texts()
    if update_golden:
        GOLDEN.write_text(text, encoding="utf-8")
    assert text == GOLDEN.read_text(encoding="utf-8")


def test_every_outcome_has_operator_message():
    assert set(operator_messages.OPERATOR_MESSAGES) == set(ALL_OUTCOMES) == set(texts.TELEGRAM_OUTCOMES)
    assert set(NOTICE_ARGS) == set(prompts.NOTICES)
    for code in ALL_OUTCOMES:
        text = operator_messages.operator_message(code, OUTCOME_FACTS[code])
        assert text and "{" not in text


def test_done_without_message_gets_default_text():
    for message in (None, "  "):
        text = operator_messages.operator_message("DONE", replace(FACTS, message=message))
        assert text == operator_messages.DONE_DEFAULT_MESSAGE


def test_notice_missing_arguments_raises():
    with pytest.raises(KeyError):
        prompts.notice("checkpoint")


def test_system_text_has_the_step_options_only_with_skills_that_take_them():
    def rules(watched, wakeable):
        text = prompts.system_text(5, MAX_WATCH_CLASSES, watched=watched, wakeable=wakeable)
        return [line for line in text.splitlines() if "stop_on" in line or "wake_on" in line or "watch" in line]

    assert rules([], []) == []
    assert [r.split(":")[0] for r in rules([], ["pause"])] == ["- wake_on"]
    watch, stop_on, search = rules(["glide", "spin", "walk"], [])
    assert "After each glide, spin and walk step" in watch and "on a glide, spin or walk step only" in stop_on
    assert "plan several glides, spins or walks with watch" in search
