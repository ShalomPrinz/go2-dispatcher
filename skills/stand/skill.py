"""Skill: stand up from sitting with StandUp, then BalanceStand so the robot can Move (skills/docs/skills.md)."""

from __future__ import annotations

from skills.runtime import SkillOutcome, actions

SETTLE_S = 3.0  # wait after BalanceStand so state_after is sampled at rest (tunable, services/robot/docs/robot.md)


def body(params: dict) -> SkillOutcome:
    return actions(("StandUp", "BalanceStand"), SETTLE_S)
