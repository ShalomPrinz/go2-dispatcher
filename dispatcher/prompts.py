"""Every fixed wording the LLM reads (dispatcher/docs/loop-and-context.md).

Operator outcome texts are in operator_messages.py, transport texts in transports/texts.py; console diagnostics,
start-up errors, the tool schema and the step-line shapes stay in their modules.
Wording is draft (docs/roadmap.md) and must stay identical in every study run.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

__all__ = [
    "SYSTEM_TEMPLATE",
    "WATCH_RULES",
    "WAKE_RULE",
    "SEARCH_RULE",
    "SKILLS_HEADER",
    "skill_names",
    "system_text",
    "system_blocks",
    "SECTION_PREVIOUS_TASK",
    "SECTION_ROBOT",
    "SECTION_TASK",
    "SECTION_BUDGET",
    "SECTION_EXECUTED",
    "SECTION_REMAINING",
    "SECTION_NOTICE",
    "SECTION_SEPARATOR",
    "NONE",
    "NOTHING_YET",
    "OMITTED_ENTRIES",
    "PREVIOUS_TASK_TEMPLATE",
    "POSTURE_TEMPLATE",
    "POSITION_TEMPLATE",
    "POSITION_UNAVAILABLE",
    "FORWARD",
    "BACKWARD",
    "LEFT",
    "RIGHT",
    "OBSTACLES_TEMPLATE",
    "OBSTACLES_UNAVAILABLE",
    "NO_READING",
    "BUDGET_TEMPLATE",
    "NOTICES",
    "notice",
    "REJECTION_HEADER",
    "REJECTION_FOOTER",
    "rejection_section",
    "ERR_MAX_TOKENS",
    "ERR_NO_TOOL_CALL",
    "ERR_UNKNOWN_TOOL",
    "HORIZON_EXCEEDED",
    "PLAN_NEEDS_STEPS",
    "STATUS_NO_STEPS",
    "STATUS_NEEDS_MESSAGE",
    "REPLAN_ONLY_PLAN",
    "REPLAN_OUT_OF_RANGE",
    "WATCH_ONLY_PLAN",
    "OPTION_SKILLS_ONLY",
    "OPTION_NO_SKILL",
    "option_not_allowed",
    "STOP_ON_KEY",
    "WAKE_ON_KEY",
    "UNKNOWN_CLASS",
    "UNKNOWN_CLASS_SUGGEST",
    "UNKNOWN_SKILL",
    "UNKNOWN_PARAM",
    "MISSING_PARAM",
    "PARAM_WRONG_TYPE",
    "EXPECTED_NUMBER",
    "EXPECTED_STRING",
    "EXPECTED_ENUM",
    "PARAM_VALUE",
    "PARAM_OUTSIDE_RANGE",
    "PARAM_BELOW_MIN",
    "PARAM_ABOVE_MAX",
    "MOTION_BUDGET_MESSAGE",
    "PRECONDITION_UNMET",
    "MALFORMED_RESPONSE",
    "KILL_STEP_TIMEOUT",
    "KILL_OPERATOR",
    "KILL_TASK_TIME_LIMIT",
    "KILL_SHUTDOWN",
    "KILL_ROBOT_SERVICE_LOST",
    "NOT_DISPATCHED_PREFIX",
    "WATCH_LINE",
    "WATCH_UNAVAILABLE",
    "WATCH_SEPARATOR",
    "WATCH_SEEN",
    "WATCH_SEEN_NO_DISTANCE",
    "WATCH_NOT_SEEN",
    "STOP_HIT",
    "STOP_HIT_WITHIN",
    "STOP_HIT_NO_DISTANCE",
    "CALL_STOP_ON",
    "CALL_WAKE_ON",
    "STOP_ON_WITHIN",
    "STOP_ON_SEPARATOR",
    "VERIFICATION_FAILED",
    "VERIFICATION_FAILED_DETAIL",
    "GOAL_NOT_REACHED",
    "POSITION_DELTA_MISSED",
    "YAW_DELTA_MISSED",
    "FAULT_TEXTS",
]

# --- System (S1, S2), dispatcher/docs/loop-and-context.md ---------------------------------------------------

SYSTEM_TEMPLATE = """\
You plan actions for a Unitree Go2 quadruped robot. An operator gives you a task in natural language. You answer by calling the submit_plan tool exactly once.

How the loop works:
- You return a plan: an ordered list of skill calls. The system runs the steps in order and then calls you again with the results.
- Each call is independent. Everything you know is in the message: the previous task, the robot's posture, position and obstacle distances, the task, the remaining budget, the steps already executed, and any steps left over from your previous plan.
- A new plan replaces any previous plan. Steps listed under "Remaining plan" do not run unless you include them again.

Rules:
- Use only skills from the skill list, with only their declared parameters, and keep values inside the declared ranges.
- A plan may contain at most {horizon} steps.
- status PLAN: one or more steps to run. message is optional.
- status DONE: the task is complete. No steps. message is required: tell the operator what was done and anything they asked to find out.
- status ABORT: the task cannot or should not be done with these skills. No steps. message is required: explain why.
- status ASK: the task is ambiguous, and the robot state and the results so far cannot settle it. No steps. message is required: one clarifying question for the operator. The task ends; the answer arrives as a new task, with this task and your question under "Previous task".
- A message that is not a robot task (a greeting, small talk, a general question): status DONE. No steps. message: one sentence that replies and says what the robot can do.
- replan_after N: stop after step N and call you again before running the rest. Use it when later steps depend on what earlier steps find. Omit it to run the whole plan.
{watch_rules}{wake_rule}{search_rule}- If a step fails, the rest of that plan is abandoned and you are called again with the failure.
- The motion budget limits total travel and total rotation for this task. A plan that would exceed it is rejected before any step runs.

Position:
- The Robot section gives the robot's position and heading relative to where it stood and faced when this task started. Every task starts from zero.
- forward, backward, left and right on that line are measured along the heading the robot had at the task's start, not its heading now. For example, "1.2 m forward, 0.4 m left of the task's start, facing 90° left" means the start is now 1.2 m to the robot's left and 0.4 m behind it.
- It was measured just now, after every step under "Executed so far"; do not add those steps again. Within this plan, account for its own earlier moves, or set replan_after to get a new value.
- It is the robot's own estimate and drifts as the robot moves. "unavailable" means the position is not known, not that the robot is at the start.

Obstacle distances:
- The Robot section gives the distance in metres to the nearest obstacle in front of, left of and right of the robot, measured when the robot state was last read. No distance is given for behind the robot; that does not mean the way behind is clear. "no reading" means the sensor reported nothing in that direction; "unavailable" means no distances are known.
- The distances were measured just now, after every step under "Executed so far"; do not subtract those steps again. Within this plan, account for its own earlier moves (after turning left 90°, the old left distance is now in front; after walking forward 1 m, the front distance is 1 m shorter), or set replan_after to get new values.
- A value is the nearest thing the sensor detected in that direction. It does not prove that the path of a walk is clear and does not say what the object is. The sensor misses glass, thin objects and low objects. "no reading" and "unavailable" do not mean the way is clear. The values are not a safety stop.
- For tasks that ask about distances, such as "walk to the wall" or "how far is the nearest thing", use the values directly."""

# The rules on a step option, in the system text only when a skill of the set takes it
WATCH_RULES = """\
- watch: optional list of COCO class names. After each {all_watched} step that ends ok, the system looks for them once and shows each one's angle and distance under that step, read like detect_object's angle_deg and distance_m.
- stop_on: optional, on a {any_watched} step only: a list of {{"class": COCO name, "within_m": optional metres}}, watched after that step. An entry that is seen, and with within_m seen at distance_m <= within_m (calibrated for 1-4 m), ends the plan there and you are called again; the remaining steps are dropped. At most {max_watch} classes are watched after a step: its stop_on first, then watch.
"""
WAKE_RULE = """\
- wake_on: optional, on a {any_wakeable} step only: a list of {{"class": COCO name, "within_m": optional metres}}, checked about once a second during the wait. The first entry seen ends the wait early, and the plan goes on with the next step; the step shows woke_on with that object's angle_deg and distance_m. Set replan_after on the {any_wakeable} step to plan from what woke it.
"""
SEARCH_RULE = """\
- To search for or approach an object, plan several {moves} with watch or stop_on rather than a detect_object step after each move.
"""

SKILLS_HEADER = "## Skills\n"


def skill_names(names: Sequence[str], word: str) -> str:
    """``a``, ``a {word} b`` or ``a, b {word} c``."""
    *head, last = names
    return f"{', '.join(head)} {word} {last}" if head else last


def system_text(horizon: int, max_watch: int, *, watched: Sequence[str], wakeable: Sequence[str]) -> str:
    """S1: ``system[0]``. ``watched`` and ``wakeable`` are the skills that declare it (contract/docs/contract.md)."""
    watch_rules = wake_rule = search_rule = ""
    if watched:
        any_watched, all_watched = skill_names(watched, "or"), skill_names(watched, "and")
        watch_rules = WATCH_RULES.format(any_watched=any_watched, all_watched=all_watched, max_watch=max_watch)
        search_rule = SEARCH_RULE.format(moves=skill_names([f"{n}s" for n in watched], "or"))
    if wakeable:
        wake_rule = WAKE_RULE.format(any_wakeable=skill_names(wakeable, "or"))
    return SYSTEM_TEMPLATE.format(
        horizon=horizon, watch_rules=watch_rules, wake_rule=wake_rule, search_rule=search_rule
    )


def system_blocks(
    horizon: int, max_watch: int, catalog_text: str, *, watched: Sequence[str], wakeable: Sequence[str]
) -> list[str]:
    """``[system[0], system[1]]`` = [S1, ``"## Skills\\n" + catalog``] (dispatcher/docs/loop-and-context.md)."""
    return [system_text(horizon, max_watch, watched=watched, wakeable=wakeable), SKILLS_HEADER + catalog_text]


# --- User message (dispatcher/docs/loop-and-context.md) -----------------------------------------------------------

SECTION_PREVIOUS_TASK = "## Previous task"
SECTION_ROBOT = "## Robot"
SECTION_TASK = "## Task"
SECTION_BUDGET = "## Budget"
SECTION_EXECUTED = "## Executed so far"
SECTION_REMAINING = "## Remaining plan"
SECTION_NOTICE = "## Notice"
SECTION_SEPARATOR = "\n\n"

NONE = "(none)"
NOTHING_YET = "(nothing yet)"
OMITTED_ENTRIES = "({n} earlier entries omitted)"

PREVIOUS_TASK_TEMPLATE = "Task: {task}\nOutcome: {outcome}\nMessage: {message}\nLast step: {last_step}"
POSTURE_TEMPLATE = "Posture: {posture}"
POSITION_TEMPLATE = "Position: {along} m {ahead}, {across} m {side} of the task's start, facing {turned}° {turn_side}"
POSITION_UNAVAILABLE = "Position: unavailable"
FORWARD = "forward"
BACKWARD = "backward"
LEFT = "left"
RIGHT = "right"
OBSTACLES_TEMPLATE = "Obstacles (m): front {front}, left {left}, right {right}"
OBSTACLES_UNAVAILABLE = "Obstacles (m): unavailable"
NO_READING = "no reading"
BUDGET_TEMPLATE = (
    "Travel: {travel_used} of {travel_max} m used\n"
    "Rotation: {rotation_used} of {rotation_max} deg used\n"
    "Failures: {failures} of {max_failures}\n"
    "Model calls: {calls_made} of {max_llm_calls}"
)

# --- Notices (dispatcher/docs/loop-and-context.md) ------------------------------------------------------------------------

NOTICES: dict[str, str] = {
    "initial": NONE,
    "plan_complete": (
        "Your previous plan ran to completion. Return DONE with a message if the "
        "task is complete; otherwise plan the next steps."
    ),
    "checkpoint": (
        "You asked to review results after step {n} of your previous plan. Its "
        'remaining steps are listed under "Remaining plan"; include them again if '
        "you still want them."
    ),
    "failure": (
        "Your previous plan failed at step {n} ({skill}): {outcome}. This is failure "
        "{f} of {max_failures}. Revise the plan to avoid that failure, or return ABORT "
        "with a message if the task cannot be done."
    ),
    "watch_hit": (
        "Your previous plan stopped after step {n} ({skill}) because its stop_on was met: {hits}. Its "
        "remaining steps were dropped. Return DONE with a message if the task is complete; otherwise plan the next steps."
    ),
}


def notice(reason: str, **args: Any) -> str:
    """Notice for a return reason. ``checkpoint`` needs ``n``; ``failure`` needs ``n``,
    ``skill``, ``outcome``, ``f``, ``max_failures``; ``watch_hit`` needs ``n``, ``skill``, ``hits``.
    Unknown reason → KeyError."""
    return NOTICES[reason].format(**args)


# --- Rejection section (schema retry only) ----------------------------------------------------

REJECTION_HEADER = "## Your previous reply was rejected"
REJECTION_FOOTER = "Call submit_plan again with a corrected plan."


def rejection_section(errors: list[str]) -> str:
    """One line per validation error (each collapsed to one line)."""
    lines = [" ".join(str(e).split()) for e in errors]
    return "\n".join([REJECTION_HEADER, *lines, REJECTION_FOOTER])


# --- Plan validation errors (dispatcher/docs/llm.md) -------------------------------------------

ERR_MAX_TOKENS = (
    "reply hit the output token limit before submit_plan was complete; reason more briefly and submit the plan sooner"
)
ERR_NO_TOOL_CALL = "no submit_plan call in reply"
ERR_UNKNOWN_TOOL = "unknown tool '{name}'; submit the plan with submit_plan"
HORIZON_EXCEEDED = "plan has {n} steps; the maximum is {horizon}"
PLAN_NEEDS_STEPS = "status PLAN needs at least one step"
STATUS_NO_STEPS = "status {status} must have no steps"
STATUS_NEEDS_MESSAGE = "status {status} needs a message"
REPLAN_ONLY_PLAN = "replan_after is only allowed with status PLAN"
REPLAN_OUT_OF_RANGE = "replan_after must be between 1 and {n}"
WATCH_ONLY_PLAN = "watch is only allowed with status PLAN"
OPTION_SKILLS_ONLY = "step {n} ({skill}): {option} is only allowed on {skills} steps"
OPTION_NO_SKILL = "step {n} ({skill}): no skill takes {option}"
STOP_ON_KEY = "step {n} stop_on"  # the {key} of UNKNOWN_CLASS for a step's stop_on
WAKE_ON_KEY = "step {n} wake_on"  # the {key} of UNKNOWN_CLASS for a step's wake_on
UNKNOWN_CLASS = "{key}: '{name}' is not a COCO class"
UNKNOWN_CLASS_SUGGEST = "{key}: '{name}' is not a COCO class; closest: {close}"


def option_not_allowed(n: int, skill: str, option: str, takers: Sequence[str]) -> str:
    """The error for ``option`` on step ``n``, whose skill is not among ``takers``, the skills that take it."""
    if not takers:
        return OPTION_NO_SKILL.format(n=n, skill=skill, option=option)
    return OPTION_SKILLS_ONLY.format(n=n, skill=skill, option=option, skills=skill_names(takers, "and"))


# --- Step errors and step lines (dispatcher/docs/loop-and-context.md) -----------------------------

UNKNOWN_SKILL = "unknown skill '{skill}'; available: {available}"
UNKNOWN_PARAM = "unknown parameter '{param}' for skill {skill}"
MISSING_PARAM = "missing parameter '{param}' for skill {skill}"
PARAM_WRONG_TYPE = "parameter '{param}' for skill {skill} must be {expected}, got {value}"
EXPECTED_NUMBER = "a finite number"
EXPECTED_STRING = "a non-empty string"
EXPECTED_ENUM = "one of {values}"
PARAM_VALUE = "parameter '{param}' for skill {skill} is {value:g}"
PARAM_OUTSIDE_RANGE = "{where}, outside {lo:g} to {hi:g}"
PARAM_BELOW_MIN = "{where}, below the minimum {lo:g}"
PARAM_ABOVE_MAX = "{where}, above the maximum {hi:g}"

# Motion-budget message; planning/budget.py fills it, kind -> unit there
MOTION_BUDGET_MESSAGE = "this step needs {need:g} {unit} of {kind} but only {left:g} {unit} remain for this task"
PRECONDITION_UNMET = "this step needs the robot to be {required}, but its posture is {posture}"

MALFORMED_RESPONSE = "skill process exited with code {rc} without a valid response"
KILL_STEP_TIMEOUT = "killed after {timeout_s:g}s timeout"
KILL_OPERATOR = "stopped by operator"
KILL_TASK_TIME_LIMIT = "task time limit reached"
KILL_SHUTDOWN = "dispatcher shutting down"
KILL_ROBOT_SERVICE_LOST = "stopped: the robot control service was lost"

NOT_DISPATCHED_PREFIX = "- rejected before running: "

# The line under a watched step (dispatcher/docs/loop-and-context.md)
WATCH_LINE = "   watch: {items}"
WATCH_UNAVAILABLE = "   watch: unavailable"
WATCH_SEPARATOR = "; "
WATCH_SEEN = "{target} {angle}° {distance} m"
WATCH_SEEN_NO_DISTANCE = "{target} {angle}° no distance"
WATCH_NOT_SEEN = "{target} not seen"
# a met stop_on entry in the watch_hit notice's {hits}, joined with WATCH_SEPARATOR
STOP_HIT = "{target} at {distance} m"
STOP_HIT_WITHIN = "{target} at {distance} m (within_m {within_m})"
STOP_HIT_NO_DISTANCE = "{target} with no distance"
# a step's stop_on inside its call, after the params; entries joined with STOP_ON_SEPARATOR
CALL_STOP_ON = "stop_on={items}"
CALL_WAKE_ON = "wake_on={items}"  # a step's wake_on, formatted like stop_on
STOP_ON_WITHIN = "{target} within {within_m} m"
STOP_ON_SEPARATOR = ", "

# A failed verdict and detected faults, as the model reads them (dispatcher/docs/loop-and-context.md)
VERIFICATION_FAILED = "verification failed"  # the failure notice's {outcome} for an ok step
VERIFICATION_FAILED_DETAIL = "verification failed: {reasons}"
GOAL_NOT_REACHED = "the step did not reach its goal"  # no fault: an unmeasured goal key failed
POSITION_DELTA_MISSED = "moved {moved:.2f} m of {expected:.2f} m"  # no fault: the distance check failed
YAW_DELTA_MISSED = "turned {turned:d} deg of {expected:d} deg"  # no fault: the yaw check failed; whole degrees
FAULT_TEXTS: dict[str, str] = {
    "fallen": "the robot fell",
    "fault_mode": "the robot is in a fault mode",
    "command_rejected": "the robot rejected the command",
}
