"""User-message assembly from fixed slots and step-line rendering shared with the transports
(dispatcher/docs/loop-and-context.md). No conversation is carried."""

from __future__ import annotations

import json
import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any, Literal, NamedTuple

from . import prompts
from .llm.surface import PromptSurface
from .models import (
    GoalMiss,
    ObstacleDistances,
    ReturnReason,
    RobotState,
    Sighting,
    StepResult,
    StopOn,
    TaskSummary,
)
from .planning.bounds import cut_message
from .planning.budget import MotionBudget
from .planning.plan import MAX_WATCH_CLASSES, PlanStep
from .planning.schema import plan_tool_schema
from .registry import Registry, registry_hash

NOT_DISPATCHED_OUTCOMES = frozenset({"rejected", "motion_budget_exceeded"})
NUM_DECIMALS = 2  # budget and obstacle numbers: round(x, 2) then :g (dispatcher/docs/loop-and-context.md)
POSITION_DECIMALS = 1  # metres on the Position line (tunable) (dispatcher/docs/loop-and-context.md)

RemainingTag = Literal["pending", "abandoned"]


# --- prompt surface (dispatcher/docs/loop-and-context.md) ----------------------------------


def build_prompt_surface(registry: Registry, horizon: int) -> PromptSurface:
    """The fixed request parts for ``registry`` and ``horizon``, built once per process."""
    catalog_text = registry.catalog_text()
    watched, wakeable = registry.watched(), registry.wakeable()
    system_text, skills_text = prompts.system_blocks(
        horizon, MAX_WATCH_CLASSES, catalog_text, watched=watched, wakeable=wakeable
    )
    tool_schema = plan_tool_schema(horizon, watched=watched, wakeable=wakeable)
    return PromptSurface(
        system=(system_text, skills_text),
        catalog_text=catalog_text,
        tool_schema=tool_schema,
        registry_hash=registry_hash(system_text, catalog_text, tool_schema),
        skills=tuple(registry.names()),
    )


# --- step-line rendering (dispatcher/docs/loop-and-context.md) -----------------------------


def format_value(v: Any) -> str:
    """Strings unquoted; numbers ``:g``; booleans ``true``/``false``; others ``json.dumps``."""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return f"{v:g}"
    if isinstance(v, str):
        return v
    return json.dumps(v, ensure_ascii=False)


def _pairs(items: Iterable[tuple[str, Any]]) -> str:
    return ", ".join(f"{k}={format_value(v)}" for k, v in items)


def format_params(skill: str, params: dict[str, Any], registry: Registry) -> str:
    """Known skill: declared params in skill.toml order, then undeclared keys in received
    order. Unknown skill: received order."""
    desc = registry.get(skill)
    if desc is None:
        return _pairs(params.items())
    declared = [(k, params[k]) for k in desc.params if k in params]
    extra = [(k, v) for k, v in params.items() if k not in desc.params]
    return _pairs(declared + extra)


def format_call(
    skill: str,
    params: dict[str, Any],
    registry: Registry,
    stop_on: Sequence[StopOn] = (),
    wake_on: Sequence[StopOn] = (),
) -> str:
    """``skill(params)``, with the step's ``stop_on`` or ``wake_on`` after the params
    (dispatcher/docs/loop-and-context.md)."""
    parts = [format_params(skill, params, registry)]
    for template, entries in ((prompts.CALL_STOP_ON, stop_on), (prompts.CALL_WAKE_ON, wake_on)):
        if entries:
            items = (
                e.name
                if e.within_m is None
                else prompts.STOP_ON_WITHIN.format(target=e.name, within_m=_num(e.within_m))
                for e in entries
            )
            parts.append(template.format(items=prompts.STOP_ON_SEPARATOR.join(items)))
    return f"{skill}({'; '.join(p for p in parts if p)})"


def _observations(sr: StepResult, registry: Registry) -> str:
    desc = registry.get(sr.ref.skill)
    if desc is None or sr.response is None:
        return ""
    obs = sr.response.observations
    shown = [(k, obs[k]) for k in desc.policy.context_observations if k in obs]
    return ": " + _pairs(shown) if shown else ""


def _failure_text(sr: StepResult) -> str:
    msg = cut_message(sr.error_message or "")
    return f"{sr.outcome}: {msg}" if msg else sr.outcome


def goal_miss_text(miss: GoalMiss) -> str:
    """A failed measured goal key as the model reads it: measured against expected."""
    if miss.key == "position_delta":
        return prompts.POSITION_DELTA_MISSED.format(moved=miss.measured, expected=miss.expected)
    return prompts.YAW_DELTA_MISSED.format(turned=round(miss.measured), expected=round(miss.expected))


def fault_note(sr: StepResult) -> str | None:
    """What a step line adds after its outcome: for a ``failed`` verdict, the faults, else the measured misses,
    else the missed goal; for a step with no verdict, the detected faults only; else None."""
    faults = ", ".join(prompts.FAULT_TEXTS[f] for f in sr.faults)
    if sr.verification == "failed":
        misses = ", ".join(goal_miss_text(m) for m in sr.goal_misses)
        return prompts.VERIFICATION_FAILED_DETAIL.format(reasons=faults or misses or prompts.GOAL_NOT_REACHED)
    return faults or None


def render_step(sr: StepResult, registry: Registry, *, numbered: bool) -> str:
    """One line for a recorded step. ``numbered=False`` drops the ``{index}. `` prefix.
    Never includes stderr or tracebacks."""
    call = format_call(sr.ref.skill, sr.ref.params, registry, sr.ref.stop_on, sr.ref.wake_on)
    if sr.outcome in NOT_DISPATCHED_OUTCOMES or sr.dispatch is None:
        return f"{prompts.NOT_DISPATCHED_PREFIX}{call} -> {_failure_text(sr)}"
    if sr.outcome == "ok":
        body = f"{call} -> ok{_observations(sr, registry)}"
    else:
        body = f"{call} -> {_failure_text(sr)}"
    note = fault_note(sr)
    if note is not None:
        body += f"; {note}"
    return f"{sr.dispatch.index}. {body}" if numbered else body


def render_remaining(plan_step: int, step: PlanStep, registry: Registry, tag: RemainingTag) -> str:
    """A Remaining plan line (dispatcher/docs/loop-and-context.md); raw params."""
    call = format_call(step.skill, step.params, registry, list(step.stops().values()))
    return f"{plan_step}. {call} [{tag}]"


# --- user message ----------------------------------------------------------------------------


def _numbered_after(steps: Sequence[PlanStep], k: int) -> tuple[tuple[int, PlanStep], ...]:
    return tuple((j, s) for j, s in enumerate(steps, start=1) if j > k)


@dataclass(frozen=True)
class Feedback:
    """What the next call is told about the last plan: return reason, Remaining plan and notice values
    (dispatcher/docs/loop-and-context.md). Build it with the constructor for its reason."""

    return_reason: ReturnReason = "initial"
    remaining: tuple[tuple[int, PlanStep], ...] = ()  # (plan_step, raw step) of the latest plan
    remaining_tag: RemainingTag | None = None
    stop_at: int | None = None  # checkpoint
    failed: StepResult | None = None  # failure: the failed or rejected step
    failures: int = 0  # failure: failure count including it
    hit: StepResult | None = None  # watch_hit: the step whose stop_on was met
    hits: tuple[tuple[StopOn, Sighting], ...] = ()  # watch_hit: the entries met, in the step's stop_on order

    @classmethod
    def plan_complete(cls) -> Feedback:
        return cls("plan_complete")

    @classmethod
    def checkpoint(cls, steps: Sequence[PlanStep], stop_at: int) -> Feedback:
        return cls("checkpoint", _numbered_after(steps, stop_at), "pending", stop_at=stop_at)

    @classmethod
    def failure(cls, steps: Sequence[PlanStep], failed: StepResult, failures: int, *, ran: int) -> Feedback:
        """``ran``: plan steps that ran, the failed one included (0 for a pre-check rejection)."""
        return cls("failure", _numbered_after(steps, ran), "abandoned", failed=failed, failures=failures)

    @classmethod
    def watch_hit(cls, hit: StepResult, hits: Sequence[tuple[StopOn, Sighting]]) -> Feedback:
        """The rest of the plan is dropped, so nothing is listed as remaining."""
        return cls("watch_hit", hit=hit, hits=tuple(hits))

    def notice(self, max_failures: int) -> str:
        if self.return_reason == "checkpoint":
            return prompts.notice("checkpoint", n=self.stop_at)
        if self.return_reason == "failure":
            assert self.failed is not None  # set by Feedback.failure
            ref = self.failed.ref
            by_verdict = self.failed.verification == "failed"  # an ok step (dispatcher/docs/loop-and-context.md)
            return prompts.notice(
                "failure",
                n=ref.plan_step,
                skill=ref.skill,
                outcome=prompts.VERIFICATION_FAILED if by_verdict else self.failed.outcome,
                f=self.failures,
                max_failures=max_failures,
            )
        if self.return_reason == "watch_hit":
            assert self.hit is not None  # set by Feedback.watch_hit
            ref = self.hit.ref
            hits = prompts.WATCH_SEPARATOR.join(_stop_hit(e, s) for e, s in self.hits)
            return prompts.notice("watch_hit", n=ref.plan_step, skill=ref.skill, hits=hits)
        return prompts.notice(self.return_reason)


@dataclass(frozen=True)
class ContextInput:
    """Per-task state the user message is built from (dispatcher/docs/loop-and-context.md)."""

    task: str  # verbatim (after the transport's .strip())
    state: RobotState | None  # last known robot state, None if unknown (dispatcher/docs/loop-and-context.md)
    origin: RobotState | None  # state read at the task's start, which the position is relative to
    budget: MotionBudget
    failures: int
    max_failures: int
    llm_calls: int  # completed LLM calls before this request
    max_llm_calls: int
    history_k: int  # cfg.loop.context_history_k
    steps: Sequence[StepResult] = ()  # every recorded step of this task, in order
    feedback: Feedback = Feedback()
    previous: TaskSummary | None = None


def _num(x: float) -> str:
    return f"{round(x, NUM_DECIMALS):g}"


def _section(header: str, body: str) -> str:
    return f"{header}\n{body}"


def previous_task_block(previous: TaskSummary | None, registry: Registry) -> str:
    if previous is None:
        return prompts.NONE
    last = render_step(previous.last_step, registry, numbered=False) if previous.last_step is not None else prompts.NONE
    return prompts.PREVIOUS_TASK_TEMPLATE.format(
        task=previous.task, outcome=previous.outcome, message=previous.message, last_step=last
    )


def _distance(d: float | None) -> str:
    return prompts.NO_READING if d is None else _num(d)


class TaskPose(NamedTuple):
    """The robot's place and heading relative to the task's start, in the axes it faced then."""

    forward_m: float
    left_m: float
    turned_left_deg: float  # within ±180


def task_pose(origin: RobotState | None, state: RobotState | None) -> TaskPose | None:
    """``state`` relative to ``origin``; None when either lacks a position or a heading."""
    if origin is None or origin.position is None or origin.imu_rpy is None:
        return None
    if state is None or state.position is None or state.imu_rpy is None:
        return None
    dx, dy = state.position[0] - origin.position[0], state.position[1] - origin.position[1]
    yaw = origin.imu_rpy[2]
    return TaskPose(
        forward_m=dx * math.cos(yaw) + dy * math.sin(yaw),
        left_m=dy * math.cos(yaw) - dx * math.sin(yaw),
        turned_left_deg=math.degrees(math.remainder(state.imu_rpy[2] - yaw, math.tau)),
    )


def position_line(pose: TaskPose | None) -> str:
    if pose is None:
        return prompts.POSITION_UNAVAILABLE
    along, across = round(pose.forward_m, POSITION_DECIMALS), round(pose.left_m, POSITION_DECIMALS)
    turned = round(pose.turned_left_deg)
    return prompts.POSITION_TEMPLATE.format(
        along=f"{abs(along):g}",
        ahead=prompts.FORWARD if along >= 0 else prompts.BACKWARD,
        across=f"{abs(across):g}",
        side=prompts.LEFT if across >= 0 else prompts.RIGHT,
        turned=abs(turned),
        turn_side=prompts.LEFT if turned >= 0 else prompts.RIGHT,
    )


def robot_block(state: RobotState | None, origin: RobotState | None) -> str:
    posture = state.posture if state is not None else "unknown"
    obstacles: ObstacleDistances | None = state.obstacle_m if state is not None else None
    if obstacles is None:
        obstacle_line = prompts.OBSTACLES_UNAVAILABLE
    else:
        obstacle_line = prompts.OBSTACLES_TEMPLATE.format(
            front=_distance(obstacles.front),
            left=_distance(obstacles.left),
            right=_distance(obstacles.right),
        )
    return "\n".join(
        [prompts.POSTURE_TEMPLATE.format(posture=posture), position_line(task_pose(origin, state)), obstacle_line]
    )


def budget_block(inp: ContextInput) -> str:
    b = inp.budget
    return prompts.BUDGET_TEMPLATE.format(
        travel_used=_num(b.used_distance_m),
        travel_max=_num(b.max_distance_m),
        rotation_used=_num(b.used_rotation_deg),
        rotation_max=_num(b.max_rotation_deg),
        failures=inp.failures,
        max_failures=inp.max_failures,
        calls_made=inp.llm_calls,
        max_llm_calls=inp.max_llm_calls,
    )


def executed_block(steps: Sequence[StepResult], registry: Registry, k: int) -> str:
    if not steps:
        return prompts.NOTHING_YET
    lines: list[str] = []
    if len(steps) > k:
        lines.append(prompts.OMITTED_ENTRIES.format(n=len(steps) - k))
        steps = steps[-k:]
    for sr in steps:
        lines.append(render_step(sr, registry, numbered=True))
        watch = watch_line(sr)
        if watch is not None:
            lines.append(watch)
    return "\n".join(lines)


def _sighting(target: str, s: Sighting | None) -> str:
    if s is None:
        return prompts.WATCH_NOT_SEEN.format(target=target)
    angle = _num(s.angle_deg) if s.angle_deg is not None else prompts.NO_READING
    if s.distance_m is None:
        return prompts.WATCH_SEEN_NO_DISTANCE.format(target=target, angle=angle)
    return prompts.WATCH_SEEN.format(target=target, angle=angle, distance=_num(s.distance_m))


def _stop_hit(entry: StopOn, s: Sighting) -> str:
    if s.distance_m is None:  # only an entry without within_m is met with no distance
        return prompts.STOP_HIT_NO_DISTANCE.format(target=entry.name)
    if entry.within_m is None:
        return prompts.STOP_HIT.format(target=entry.name, distance=_num(s.distance_m))
    return prompts.STOP_HIT_WITHIN.format(target=entry.name, distance=_num(s.distance_m), within_m=_num(entry.within_m))


def watch_line(sr: StepResult) -> str | None:
    """The line under a watched step: each class seen or not, or unavailable on an error; None if not watched."""
    if sr.watch_error is not None:
        return prompts.WATCH_UNAVAILABLE
    if sr.watch is None:
        return None
    return prompts.WATCH_LINE.format(items=prompts.WATCH_SEPARATOR.join(_sighting(c, s) for c, s in sr.watch.items()))


def remaining_block(remaining: Sequence[tuple[int, PlanStep]], tag: RemainingTag | None, registry: Registry) -> str:
    if not remaining or tag is None:
        return prompts.NONE
    return "\n".join(render_remaining(n, step, registry, tag) for n, step in remaining)


def build_user_message(inp: ContextInput, registry: Registry) -> str:
    """The single user message (dispatcher/docs/loop-and-context.md).

    Sections in fixed order, one blank line between.
    """
    sections = [
        _section(prompts.SECTION_PREVIOUS_TASK, previous_task_block(inp.previous, registry)),
        _section(prompts.SECTION_ROBOT, robot_block(inp.state, inp.origin)),
        _section(prompts.SECTION_TASK, inp.task),
        _section(prompts.SECTION_BUDGET, budget_block(inp)),
        _section(prompts.SECTION_EXECUTED, executed_block(inp.steps, registry, inp.history_k)),
        _section(
            prompts.SECTION_REMAINING, remaining_block(inp.feedback.remaining, inp.feedback.remaining_tag, registry)
        ),
        _section(prompts.SECTION_NOTICE, inp.feedback.notice(inp.max_failures)),
    ]
    return prompts.SECTION_SEPARATOR.join(sections)


def schema_retry_message(user: str, errors: list[str]) -> str:
    """The rebuilt user message, byte-identical, + ``"\\n\\n"`` + the Rejection section (dispatcher/docs/llm.md)."""
    return user + prompts.SECTION_SEPARATOR + prompts.rejection_section(errors)
