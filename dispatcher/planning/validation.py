"""Reply checks and plan validation (dispatcher/docs/loop-and-context.md, dispatcher/docs/llm.md)."""

from __future__ import annotations

import difflib
import math
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from contract.vision import COCO_CLASSES

from .. import prompts
from ..models import ToolCall
from ..registry import Registry
from .plan import Plan
from .schema import TOOL_NAME

__all__ = [
    "RejectionKind",
    "PlanPath",
    "ROOT_LOC",
    "Coercion",
    "DroppedCall",
    "MergedReply",
    "merge_tool_calls",
    "coerce_params",
    "validate_tool_input",
    "PlanCheck",
    "check_reply",
]

RejectionKind = Literal["none", "schema", "horizon", "semantic", "no_tool_call", "max_tokens"]
PlanPath = Literal["submit_plan", "skill_calls", "mixed"]
FINAL_STATUSES = ("DONE", "ABORT", "ASK")

# loc label for a pydantic error that has no location (the whole input is wrong)
ROOT_LOC = "input"
CLASS_SUGGESTIONS_N = 3  # as detect_object suggests for an unknown target
CLASS_SUGGESTIONS_CUTOFF = 0.5


def _schema_errors(e: ValidationError) -> list[str]:
    out: list[str] = []
    for err in e.errors():
        loc = ".".join(str(p) for p in err["loc"]) or ROOT_LOC
        out.append(f"{loc}: {err['msg']}")
    return out


def _semantic_errors(plan: Plan, registry: Registry) -> list[str]:
    errors: list[str] = []
    watched, wakeable = registry.watched(), registry.wakeable()
    s = plan.status
    n = len(plan.steps)
    if s == "PLAN" and n == 0:
        errors.append(prompts.PLAN_NEEDS_STEPS)
    if s in ("DONE", "ABORT", "ASK"):
        if n > 0:
            errors.append(prompts.STATUS_NO_STEPS.format(status=s))
        if s in ("ABORT", "ASK") and (plan.message is None or not plan.message.strip()):
            errors.append(prompts.STATUS_NEEDS_MESSAGE.format(status=s))
    if plan.replan_after is not None:
        if s != "PLAN":
            errors.append(prompts.REPLAN_ONLY_PLAN)
        elif not 1 <= plan.replan_after <= n:
            errors.append(prompts.REPLAN_OUT_OF_RANGE.format(n=n))
    if plan.watch and s != "PLAN":
        errors.append(prompts.WATCH_ONLY_PLAN)
    for i, step in enumerate(plan.steps, start=1):
        if step.stop_on and step.skill not in watched:
            errors.append(prompts.option_not_allowed(i, step.skill, "stop_on", watched))
        key = prompts.STOP_ON_KEY.format(n=i)
        errors.extend(_unknown_class(key, name) for name in step.stops() if name not in COCO_CLASSES)
        if step.wake_on and step.skill not in wakeable:
            errors.append(prompts.option_not_allowed(i, step.skill, "wake_on", wakeable))
        key = prompts.WAKE_ON_KEY.format(n=i)
        names = dict.fromkeys(e.name for e in step.wake_on)
        errors.extend(_unknown_class(key, name) for name in names if name not in COCO_CLASSES)
    errors.extend(_unknown_class("watch", name) for name in dict.fromkeys(plan.watch) if name not in COCO_CLASSES)
    return errors


def _unknown_class(key: str, name: str) -> str:
    close = difflib.get_close_matches(name, COCO_CLASSES, n=CLASS_SUGGESTIONS_N, cutoff=CLASS_SUGGESTIONS_CUTOFF)
    if close:
        return prompts.UNKNOWN_CLASS_SUGGEST.format(key=key, name=name, close=", ".join(close))
    return prompts.UNKNOWN_CLASS.format(key=key, name=name)


def validate_tool_input(raw: Any, horizon: int, registry: Registry) -> tuple[Plan | None, list[str], RejectionKind]:
    """Returns (plan, errors, rejection_kind). Plans are never truncated: an over-long plan is
    rejected as a whole."""
    errors: list[str] = []

    # 1. horizon, on the raw input, before pydantic
    kind: RejectionKind = "none"
    if isinstance(raw, dict) and isinstance(raw.get("steps"), list) and len(raw["steps"]) > horizon:
        kind = "horizon"
        errors.append(prompts.HORIZON_EXCEEDED.format(n=len(raw["steps"]), horizon=horizon))

    # 2. schema
    plan: Plan | None = None
    schema_errors: list[str] = []
    try:
        plan = Plan.model_validate(raw)
    except ValidationError as e:
        schema_errors = _schema_errors(e)
    errors.extend(schema_errors)

    # 3. semantic, only if the schema passed
    semantic_errors = _semantic_errors(plan, registry) if plan is not None else []
    errors.extend(semantic_errors)

    # 4. rejection kind: horizon first
    if kind == "none" and schema_errors:
        kind = "schema"
    elif kind == "none" and semantic_errors:
        kind = "semantic"

    # 5. a plan only if there are no errors at all
    return (plan if not errors else None), errors, kind


# --- merging the tool calls of one reply (dispatcher/docs/llm.md) -------------------------------


class Coercion(BaseModel):
    """One param value changed before the bounds check: ``raw`` as received, ``value`` as used."""

    model_config = ConfigDict(extra="forbid")

    step: int  # 1-based position in the merged plan
    skill: str
    param: str
    raw: Any
    value: Any


class DroppedCall(BaseModel):
    """A tool call that did not enter the plan; ``call`` is its 1-based position among the reply's tool calls."""

    model_config = ConfigDict(extra="forbid")

    call: int
    name: str
    reason: Literal["after_submit_plan", "final_status"]


@dataclass
class MergedReply:
    tool_input: Any | None  # the plan input to validate; None if the reply has no tool call
    plan_path: PlanPath | None
    dropped: list[DroppedCall] = field(default_factory=list)
    unknown: list[str] = field(default_factory=list)  # names that are neither submit_plan nor a skill


def merge_tool_calls(calls: Sequence[ToolCall], registry: Registry) -> MergedReply:
    """Reads the tool calls in order: a skill-named call adds one step, a submit_plan call adds its steps, sets the
    rest of the plan and ends the sequence (dispatcher/docs/llm.md)."""
    if not calls:
        return MergedReply(tool_input=None, plan_path=None)
    unknown: list[str] = []
    skill_steps: list[dict[str, Any]] = []
    skill_calls: list[int] = []  # positions of the skill calls, for dropping them
    for pos, call in enumerate(calls, start=1):
        if call.name == TOOL_NAME:
            later = enumerate(calls[pos:], start=pos + 1)
            dropped = [DroppedCall(call=p, name=c.name, reason="after_submit_plan") for p, c in later]
            raw = call.input
            if not skill_steps:
                return MergedReply(raw, "submit_plan", dropped, unknown)
            status = raw.get("status") if isinstance(raw, dict) else None
            if not isinstance(raw, dict) or (isinstance(status, str) and status.strip().upper() in FINAL_STATUSES):
                # a final status wins over the skill calls before it; a non-object input fails the schema
                lost = [DroppedCall(call=p, name=calls[p - 1].name, reason="final_status") for p in skill_calls]
                return MergedReply(raw, "submit_plan", lost + dropped, unknown)
            return MergedReply(_prepend(raw, skill_steps), "mixed", dropped, unknown)
        if registry.get(call.name) is not None:
            skill_steps.append({"skill": call.name, "params": call.input})
            skill_calls.append(pos)
        else:
            unknown.append(call.name)
    return MergedReply({"status": "PLAN", "steps": skill_steps}, "skill_calls", [], unknown)


def _prepend(raw: dict, skill_steps: list[dict[str, Any]]) -> dict:
    """submit_plan input with the skill steps before its own; an integer ``replan_after`` shifts by their count."""
    own = raw.get("steps", [])
    merged = {**raw, "steps": skill_steps + own if isinstance(own, list) else own}
    r = raw.get("replan_after")
    if isinstance(r, int) and not isinstance(r, bool):
        merged["replan_after"] = r + len(skill_steps)
    return merged


# --- param coercion (dispatcher/docs/loop-and-context.md) ----------------------------------------

_INT_RE = re.compile(r"[+-]?\d+")
_FLOAT_RE = re.compile(r"[+-]?(\d+\.\d*|\.\d+|\d+)([eE][+-]?\d+)?")


def _number(text: str) -> int | float | None:
    t = text.strip()
    if _INT_RE.fullmatch(t):
        try:
            return int(t)
        except ValueError:  # over Python's int-string digit limit; left for the bounds check
            return None
    if _FLOAT_RE.fullmatch(t):
        v = float(t)
        return v if math.isfinite(v) else None
    return None


def coerce_params(tool_input: Any, registry: Registry) -> tuple[Any, list[Coercion]]:
    """From each declared param type: a numeric string becomes an int or float for ``number``, a string is trimmed
    for ``string`` and ``enum``. Anything else is left for the bounds check. Returns the new input and every change."""
    steps = tool_input.get("steps") if isinstance(tool_input, dict) else None
    if not isinstance(steps, list):
        return tool_input, []
    coercions: list[Coercion] = []
    new_steps: list[Any] = []
    for i, step in enumerate(steps, start=1):
        skill = step.get("skill") if isinstance(step, dict) else None
        desc = registry.get(skill) if isinstance(skill, str) else None
        params = step.get("params") if isinstance(step, dict) else None
        if desc is None or not isinstance(params, dict):
            new_steps.append(step)
            continue
        new_params = dict(params)
        for p, raw in params.items():
            spec = desc.params.get(p)
            if spec is None or not isinstance(raw, str):
                continue
            value: Any = _number(raw) if spec.type == "number" else raw.strip()
            if value is not None and value != raw:
                new_params[p] = value
                coercions.append(Coercion(step=i, skill=desc.name, param=p, raw=raw, value=value))
        new_steps.append({**step, "params": new_params})
    return {**tool_input, "steps": new_steps}, coercions


# --- the reply check ------------------------------------------------------------------------


class PlanCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")

    plan: Plan | None  # set iff errors is empty
    errors: list[str]
    rejection_kind: RejectionKind
    tool_input: Any  # the merged, coerced plan input that was validated; None without a tool call
    plan_path: PlanPath | None  # None without a tool call
    coercions: list[Coercion]
    dropped: list[DroppedCall]


def check_reply(calls: Sequence[ToolCall], *, cut_off: bool, horizon: int, registry: Registry) -> PlanCheck:
    """Response handling then plan validation, in the order of dispatcher/docs/llm.md. ``calls`` are the reply's
    tool calls in order; ``cut_off`` is true when the reply hit the token limit."""
    merged = merge_tool_calls(calls, registry)
    tool_input, coercions = coerce_params(merged.tool_input, registry)

    def result(plan: Plan | None, errors: list[str], kind: RejectionKind) -> PlanCheck:
        return PlanCheck(
            plan=plan,
            errors=errors,
            rejection_kind=kind,
            tool_input=tool_input,
            plan_path=merged.plan_path,
            coercions=coercions,
            dropped=merged.dropped,
        )

    if cut_off:
        return result(None, [prompts.ERR_MAX_TOKENS], "max_tokens")
    if tool_input is None:
        return result(None, [prompts.ERR_NO_TOOL_CALL], "no_tool_call")
    if merged.unknown:
        return result(None, [prompts.ERR_UNKNOWN_TOOL.format(name=n) for n in merged.unknown], "schema")
    return result(*validate_tool_input(tool_input, horizon, registry))
