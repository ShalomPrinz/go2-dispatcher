"""The submit_plan tool schema (dispatcher/docs/loop-and-context.md)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, get_args

from .. import prompts
from .plan import MAX_WATCH_CLASSES, PlanStatus

__all__ = ["TOOL_NAME", "TOOL_REQUIRED", "STEP_REQUIRED", "plan_tool_schema"]

TOOL_NAME = "submit_plan"
TOOL_REQUIRED = ["status", "steps"]
STEP_REQUIRED = ["skill", "params"]

_CLASS_ENTRY = {  # one stop_on or wake_on entry
    "type": "object",
    "properties": {
        "class": {"type": "string", "description": "COCO class name."},
        "within_m": {"type": "number", "exclusiveMinimum": 0},
    },
    "required": ["class"],
    "additionalProperties": False,
}


def _stop_on(watched: Sequence[str]) -> dict[str, Any]:
    return {
        "type": "array",
        "description": f"Optional, {prompts.skill_names(watched, 'and')} steps only. Ends the plan after this step "
        "when an entry is seen; watched too. With within_m, only when seen at distance_m "
        f"<= within_m. Its classes, then watch: the first {MAX_WATCH_CLASSES} distinct "
        "classes are used.",
        "items": _CLASS_ENTRY,
    }


def _wake_on(wakeable: Sequence[str]) -> dict[str, Any]:
    return {
        "type": "array",
        "description": f"Optional, {prompts.skill_names(wakeable, 'and')} steps only. Checked about once a second "
        "during the wait; the first entry seen ends the wait early and the plan goes on. With within_m, "
        f"only when seen at distance_m <= within_m. The first {MAX_WATCH_CLASSES} distinct "
        "classes are used.",
        "items": _CLASS_ENTRY,
    }


def _watch(watched: Sequence[str]) -> dict[str, Any]:
    return {
        "type": "array",
        "items": {"type": "string"},
        "description": "Optional, PLAN only. COCO class names to look for after each "
        f"{prompts.skill_names(watched, 'and')} step that ends ok; the result is shown under that step.",
    }


def plan_tool_schema(horizon: int, *, watched: Sequence[str], wakeable: Sequence[str]) -> dict:
    """The hand-written submit_plan tool definition, with ``maxItems = horizon``. ``watch``, ``stop_on`` and
    ``wake_on`` are in it only when a skill takes them (dispatcher/docs/loop-and-context.md)."""
    return {
        "name": TOOL_NAME,
        "description": "Submit your plan for the current task. Call this exactly once.",
        "input_schema": {
            "type": "object",
            "properties": {
                "status": {
                    "type": "string",
                    "enum": list(get_args(PlanStatus)),
                    "description": "PLAN: run the steps. DONE: task complete, no steps. "
                    "ABORT: cannot or should not be done, no steps. "
                    "ASK: ambiguous, message is a question for the operator, no steps.",
                },
                "steps": {
                    "type": "array",
                    "maxItems": horizon,
                    "description": "Skill calls to run in order. Empty for DONE, ABORT and ASK.",
                    "items": {
                        "type": "object",
                        "properties": {
                            "skill": {"type": "string", "description": "Skill name from the skill list."},
                            "params": {"type": "object", "description": "Parameter values for this skill."},
                            **({"stop_on": _stop_on(watched)} if watched else {}),
                            **({"wake_on": _wake_on(wakeable)} if wakeable else {}),
                        },
                        "required": list(STEP_REQUIRED),
                        "additionalProperties": False,
                    },
                },
                "replan_after": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "Optional. Stop after this step number and call again before running the rest.",
                },
                **({"watch": _watch(watched)} if watched else {}),
                "message": {
                    "type": "string",
                    "description": "Required for DONE, ABORT and ASK: text for the operator. Optional for PLAN.",
                },
            },
            "required": list(TOOL_REQUIRED),
            "additionalProperties": False,
        },
    }
