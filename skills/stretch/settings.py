"""This system's settings of skill `stretch`: POLICY (skills/docs/skills.md)."""

from __future__ import annotations

from contract import policy
from skills.runtime import runner
from skills.stretch import skill

TIMEOUT_S = 20.0  # (tunable)

POLICY = policy.SkillPolicy(name="stretch", timeout=TIMEOUT_S)


def main() -> None:
    runner.run_skill(POLICY, skill.body)
