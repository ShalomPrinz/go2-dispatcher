"""This system's settings of skill `sit`: POLICY (skills/docs/skills.md)."""

from __future__ import annotations

from contract import policy
from skills.runtime import runner
from skills.sit import skill

TIMEOUT_S = 15.0  # (tunable)

POLICY = policy.SkillPolicy(name="sit", timeout=TIMEOUT_S)


def main() -> None:
    runner.run_skill(POLICY, skill.body)
