"""Skill: lower the body to the ground with StandDown (skills/docs/skills.md)."""

from __future__ import annotations

from skills.runtime import SkillOutcome, single_action

SETTLE_S = 3.0  # wait after StandDown so state_after is sampled at rest (tunable, services/robot/docs/robot.md)


def body(params: dict) -> SkillOutcome:
    return single_action("StandDown", SETTLE_S)
