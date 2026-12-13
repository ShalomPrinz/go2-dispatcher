"""Skill: the robot's built-in stretch routine (skills/docs/skills.md)."""

from __future__ import annotations

from skills.runtime import SkillOutcome, single_action

SETTLE_S = 6.0  # wait after Stretch so state_after is sampled at rest (tunable, services/robot/docs/robot.md)


def body(params: dict) -> SkillOutcome:
    return single_action("Stretch", SETTLE_S)
