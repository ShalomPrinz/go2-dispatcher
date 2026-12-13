"""This system's settings of skill `stand`: POLICY (skills/docs/skills.md)."""

from __future__ import annotations

from contract import policy
from skills.runtime import runner
from skills.stand import skill

TIMEOUT_S = 20.0  # two SDK reply waits plus the settle wait (tunable)

POLICY = policy.SkillPolicy(name="stand", timeout=TIMEOUT_S)


def main() -> None:
    runner.run_skill(POLICY, skill.body)
