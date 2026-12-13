"""This system's settings of skill `walk`: POLICY and the move's cap and lead time (skills/docs/skills.md)."""

from __future__ import annotations

from contract import policy
from services.robot import ramp
from skills.runtime import motion, runner
from skills.walk import skill

CAP_FACTOR = 1.6  # cap on the closed-loop walk: nominal time x factor + CAP_S; fitted at 0.3 m/s (tunable, skills.md)
CAP_S = ramp.LINEAR_S + 0.5  # s, covers the start ramp (tunable)
LEAD_S = (
    ramp.LINEAR_S
)  # start-ramp time of an open-loop walk, when no fresh position is readable at the start (robot.md)
MOVE = motion.CappedMove(CAP_FACTOR, CAP_S, LEAD_S)

POLICY = policy.SkillPolicy(
    name="walk",
    timeout=lambda p: MOVE.timeout(skill.nominal_s(p)),
    cost=lambda p: policy.MotionCost(distance_m=p["distance_m"]),
    context_observations=("closed_loop", "walked_m"),
)


def main() -> None:
    runner.run_skill(POLICY, skill.body, capped_move=MOVE)
