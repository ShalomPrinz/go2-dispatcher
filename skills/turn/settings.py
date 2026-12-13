"""This system's settings of skill `turn`: POLICY and the move's cap and lead time (skills/docs/skills.md)."""

from __future__ import annotations

from contract import policy
from services.robot import ramp
from skills.runtime import motion, runner
from skills.turn import skill

CAP_FACTOR = 1.25  # cap on the closed-loop turn: nominal time x factor + CAP_S (tunable, services/robot/docs/robot.md)
CAP_S = 0.5  # s, covers the start ramp (tunable)
LEAD_S = ramp.YAW_S  # start-ramp time of an open-loop turn, when no fresh yaw is readable at the start (robot.md)
MOVE = motion.CappedMove(CAP_FACTOR, CAP_S, LEAD_S)

POLICY = policy.SkillPolicy(
    name="turn",
    timeout=lambda p: MOVE.timeout(skill.nominal_s(p)),
    cost=lambda p: policy.MotionCost(rotation_deg=p["angle_deg"]),
    context_observations=("closed_loop", "turned_deg"),
)


def main() -> None:
    runner.run_skill(POLICY, skill.body, capped_move=MOVE)
