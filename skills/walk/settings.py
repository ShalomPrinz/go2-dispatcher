"""This system's settings of skill `walk`: POLICY (skills/docs/skills.md)."""

from __future__ import annotations

from contract import policy
from skills.runtime import motion, runner
from skills.walk import skill

POLICY = policy.SkillPolicy(
    name="walk",
    timeout=lambda p: motion.motion_timeout(skill.MOVE.cap(skill.nominal_s(p))),
    cost=lambda p: policy.MotionCost(distance_m=p["distance_m"]),
    context_observations=("closed_loop", "walked_m"),
)


def main() -> None:
    runner.run_skill(POLICY, skill.body)
