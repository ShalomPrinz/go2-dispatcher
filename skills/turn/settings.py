"""This system's settings of skill `turn`: POLICY (skills/docs/skills.md)."""

from __future__ import annotations

from contract import policy
from skills.runtime import motion, runner
from skills.turn import skill

POLICY = policy.SkillPolicy(
    name="turn",
    timeout=lambda p: motion.motion_timeout(skill.MOVE.cap(skill.nominal_s(p))),
    cost=lambda p: policy.MotionCost(rotation_deg=p["angle_deg"]),
    context_observations=("closed_loop", "turned_deg"),
)


def main() -> None:
    runner.run_skill(POLICY, skill.body)
