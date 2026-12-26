"""Skill: walk in a straight line by a distance, then stop (skills/docs/skills.md)."""

from __future__ import annotations

from skills.runtime import LINEAR_RAMP_S, CappedMove, SkillOutcome, Velocity, move_toward

VELOCITY_MPS = 0.6  # m/s, unverified on the robot above 0.5 m/s (skills.md)
# direction -> (vx, vy) as multiples of VELOCITY_MPS
DIRECTION_VECTORS = {"forward": (1, 0), "backward": (-1, 0), "left": (0, 1), "right": (0, -1)}
CAP_FACTOR = 1.6  # cap on the closed-loop walk: nominal time x factor + CAP_S; fitted at 0.3 m/s (tunable, skills.md)
CAP_S = LINEAR_RAMP_S + 0.5  # s, covers the start ramp (tunable)
LEAD_S = LINEAR_RAMP_S  # start-ramp time of an open-loop walk, when no fresh position is readable at the start
MOVE = CappedMove(CAP_FACTOR, CAP_S, LEAD_S)


def nominal_s(params: dict) -> float:
    return float(params["distance_m"]) / VELOCITY_MPS


def body(params: dict) -> SkillOutcome:
    direction = params["direction"]
    distance_m = float(params["distance_m"])
    sx, sy = DIRECTION_VECTORS[direction]
    velocity = Velocity(sx * VELOCITY_MPS, sy * VELOCITY_MPS, 0.0)
    obs = {"direction": direction, "distance_m": distance_m}
    return move_toward(MOVE, velocity, nominal_s(params), obs, distance_m=distance_m)
