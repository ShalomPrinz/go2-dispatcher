"""Skill: walk in a straight line by a distance, then stop (skills/docs/skills.md)."""

from __future__ import annotations

from skills.runtime import SkillOutcome, Velocity, move_toward

VELOCITY_MPS = 0.6  # m/s, unverified on the robot above 0.5 m/s (skills.md)
# direction -> (vx, vy) as multiples of VELOCITY_MPS
DIRECTION_VECTORS = {"forward": (1, 0), "backward": (-1, 0), "left": (0, 1), "right": (0, -1)}


def nominal_s(params: dict) -> float:
    return float(params["distance_m"]) / VELOCITY_MPS


def body(params: dict) -> SkillOutcome:
    direction = params["direction"]
    distance_m = float(params["distance_m"])
    sx, sy = DIRECTION_VECTORS[direction]
    velocity = Velocity(sx * VELOCITY_MPS, sy * VELOCITY_MPS, 0.0)
    obs = {"direction": direction, "distance_m": distance_m}
    return move_toward(velocity, nominal_s(params), obs, distance_m=distance_m)
