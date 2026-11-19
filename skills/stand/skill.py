"""Skill: stand up from sitting with StandUp, then BalanceStand so the robot can Move (skills/docs/skills.md)."""

from __future__ import annotations

from contract import policy
from contract.runtime import SkillOutcome
from skills.runtime import motion, runner

TIMEOUT_S = 20.0  # two SDK reply waits plus the settle wait (tunable)
SETTLE_S = 3.0  # wait after BalanceStand so state_after is sampled at rest (tunable, services/robot/docs/robot.md)

POLICY = policy.SkillPolicy(name="stand", timeout=TIMEOUT_S)


def body(params: dict) -> SkillOutcome:
    return motion.actions(("StandUp", "BalanceStand"), SETTLE_S)


def main() -> None:
    runner.run_skill(POLICY, body)
