"""The submit_plan tool schema (dispatcher/docs/loop-and-context.md)."""

from __future__ import annotations

from typing import get_args

from .plan import MAX_WATCH_CLASSES, PlanStatus

__all__ = ["TOOL_NAME", "TOOL_REQUIRED", "STEP_REQUIRED", "plan_tool_schema"]

TOOL_NAME = "submit_plan"
TOOL_REQUIRED = ["status", "steps"]
STEP_REQUIRED = ["skill", "params"]


def plan_tool_schema(horizon: int) -> dict:
    """The hand-written submit_plan tool definition, with ``maxItems = horizon``."""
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
                            "stop_on": {
                                "type": "array",
                                "description": "Optional, turn and walk steps only. Ends the plan after this step "
                                "when an entry is seen; watched too. With within_m, only when seen at distance_m "
                                f"<= within_m. Its classes, then watch: the first {MAX_WATCH_CLASSES} distinct "
                                "classes are used.",
                                "items": {
                                    "type": "object",
                                    "properties": {
                                        "class": {"type": "string", "description": "COCO class name."},
                                        "within_m": {"type": "number", "exclusiveMinimum": 0},
                                    },
                                    "required": ["class"],
                                    "additionalProperties": False,
                                },
                            },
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
                "watch": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional, PLAN only. COCO class names to look for after each turn and walk step "
                    "that ends ok; the result is shown under that step.",
                },
                "message": {
                    "type": "string",
                    "description": "Required for DONE, ABORT and ASK: text for the operator. Optional for PLAN.",
                },
            },
            "required": list(TOOL_REQUIRED),
            "additionalProperties": False,
        },
    }
