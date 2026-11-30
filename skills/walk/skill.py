"""Skill: walk in a straight line by a distance, then stop (skills/docs/skills.md)."""

from __future__ import annotations

from dataclasses import replace

from contract import policy
from contract.runtime import SkillOutcome
from services.robot import ramp
from services.robot.protocol import MoveTarget
from skills.runtime import motion, runner

VELOCITY_MPS = 0.6  # m/s, unverified on the robot above 0.5 m/s (skills.md)
CAP_FACTOR = 1.6  # cap on the closed-loop walk: nominal time x factor + CAP_S; fitted at 0.3 m/s (tunable, skills.md)
CAP_S = ramp.LINEAR_S + 0.5  # s, covers the start ramp (tunable)
LEAD_S = (
    ramp.LINEAR_S
)  # start-ramp time of an open-loop walk, when no fresh position is readable at the start (robot.md)
# direction -> (vx, vy) as multiples of VELOCITY_MPS
DIRECTION_VECTORS = {"forward": (1, 0), "backward": (-1, 0), "left": (0, 1), "right": (0, -1)}


def _motion_s(params: dict) -> float:
    return float(params["distance_m"]) / VELOCITY_MPS * CAP_FACTOR + CAP_S


POLICY = policy.SkillPolicy(
    name="walk",
    timeout=lambda p: motion.motion_timeout(_motion_s(p)),
    cost=lambda p: policy.MotionCost(distance_m=p["distance_m"]),
    context_observations=("closed_loop", "walked_m"),
)


def body(params: dict) -> SkillOutcome:
    direction = params["direction"]
    distance_m = float(params["distance_m"])
    sx, sy = DIRECTION_VECTORS[direction]
    target = MoveTarget(distance_m=distance_m, lead_s=LEAD_S)
    velocity = motion.Velocity(sx * VELOCITY_MPS, sy * VELOCITY_MPS, 0.0)
    outcome = motion.move(velocity, _motion_s(params), target)
    return replace(outcome, observations={"direction": direction, "distance_m": distance_m, **outcome.observations})


def main() -> None:
    runner.run_skill(POLICY, body)
