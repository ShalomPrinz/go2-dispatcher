"""Skill: walk in a straight line by a distance, then stop (skills/docs/skills.md)."""

from __future__ import annotations

from contract import policy
from contract.runtime import SkillOutcome
from services.robot import ramp
from skills.runtime import motion, runner

VELOCITY_MPS = 0.6  # m/s, unverified on the robot above 0.5 m/s (skills.md)
CAP_FACTOR = 1.6  # cap on the closed-loop walk: nominal time x factor + CAP_S; fitted at 0.3 m/s (tunable, skills.md)
CAP_S = ramp.LINEAR_S + 0.5  # s, covers the start ramp (tunable)
LEAD_S = (
    ramp.LINEAR_S
)  # start-ramp time of an open-loop walk, when no fresh position is readable at the start (robot.md)
# direction -> (vx, vy) as multiples of VELOCITY_MPS
DIRECTION_VECTORS = {"forward": (1, 0), "backward": (-1, 0), "left": (0, 1), "right": (0, -1)}
MOVE = motion.CappedMove(CAP_FACTOR, CAP_S, LEAD_S)


def _nominal_s(params: dict) -> float:
    return float(params["distance_m"]) / VELOCITY_MPS


POLICY = policy.SkillPolicy(
    name="walk",
    timeout=lambda p: MOVE.timeout(_nominal_s(p)),
    cost=lambda p: policy.MotionCost(distance_m=p["distance_m"]),
    context_observations=("closed_loop", "walked_m"),
)


def body(params: dict) -> SkillOutcome:
    direction = params["direction"]
    distance_m = float(params["distance_m"])
    sx, sy = DIRECTION_VECTORS[direction]
    velocity = motion.Velocity(sx * VELOCITY_MPS, sy * VELOCITY_MPS, 0.0)
    obs = {"direction": direction, "distance_m": distance_m}
    return MOVE.run(velocity, _nominal_s(params), obs, distance_m=distance_m)


def main() -> None:
    runner.run_skill(POLICY, body)
