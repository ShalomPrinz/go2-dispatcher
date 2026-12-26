"""Skill: turn in place by an angle, then stop (skills/docs/skills.md). Degrees in the interface."""

from __future__ import annotations

import math

from skills.runtime import YAW_RAMP_S, YAW_SIGN, CappedMove, SkillOutcome, Velocity, move_toward

YAW_RATE_RPS = 2.0  # rad/s, unverified on the robot above 1.0 rad/s (skills.md)
CAP_FACTOR = 1.25  # cap on the closed-loop turn: nominal time x factor + CAP_S (tunable, services/robot/docs/robot.md)
CAP_S = 0.5  # s, covers the start ramp (tunable)
LEAD_S = YAW_RAMP_S  # start-ramp time of an open-loop turn, when no fresh yaw is readable at the start
MOVE = CappedMove(CAP_FACTOR, CAP_S, LEAD_S)


def nominal_s(params: dict) -> float:
    return math.radians(float(params["angle_deg"])) / YAW_RATE_RPS


def body(params: dict) -> SkillOutcome:
    direction = params["direction"]
    angle_deg = float(params["angle_deg"])
    sign = YAW_SIGN[direction]
    velocity = Velocity(0.0, 0.0, sign * YAW_RATE_RPS)
    obs = {"direction": direction, "angle_deg": angle_deg}
    return move_toward(MOVE, velocity, nominal_s(params), obs, yaw_rad=sign * math.radians(angle_deg))
