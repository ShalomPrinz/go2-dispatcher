"""Step verdicts from sampled state: fault detection and goal verification (dispatcher/docs/loop-and-context.md)."""

from __future__ import annotations

import math
from typing import Any, NamedTuple

from contract.constants import YAW_SIGN
from contract.manifest import Expectation, PositionDelta, YawDelta
from contract.schema import ErrorCode, Posture, RobotState, SkillResponse

from ..models import Fault, GoalMiss, Verdict

# Fault thresholds: assumed signatures, unverified on the robot (tunable) (dispatcher/docs/loop-and-context.md)
FALLEN_TILT_RAD = 0.5  # |roll| or |pitch| above this (about 29 deg) is a fall; standing stays within 0.14 rad
FAULT_MODES = frozenset({7})  # sport mode 7, damping: the robot is not holding itself up
# an SDK call returned non-zero; ErrorCode is a str, so the response's plain code matches (contract/docs/contract.md)
REJECTED_ERROR_CODES = frozenset({ErrorCode.SDK_ERROR})

__all__ = ["Verification", "GoalCheck", "detect_faults", "check_goal", "verify"]


class Verification(NamedTuple):
    verdict: Verdict | None  # None: the step's outcome was not ok, so no goal check ran
    faults: list[Fault]
    misses: list[GoalMiss]  # measured keys that failed; only when the goal check set "failed"


def detect_faults(response: SkillResponse | None) -> list[Fault] | None:
    """Universal faults in the step's response; None when ``state_after`` is missing and none was found."""
    faults: list[Fault] = []
    if response is not None and response.error is not None and response.error.code in REJECTED_ERROR_CODES:
        faults.append("command_rejected")
    after = response.state_after if response is not None else None
    if after is not None:
        if after.imu_rpy is not None and max(abs(after.imu_rpy[0]), abs(after.imu_rpy[1])) > FALLEN_TILT_RAD:
            faults.append("fallen")
        if after.mode is not None and after.mode in FAULT_MODES:
            faults.append("fault_mode")
    elif not faults:
        return None
    return faults


def _posture(expected: Posture, after: RobotState) -> Verdict:
    if after.posture == "unknown" and after.body_height is None:
        return "unavailable"
    return "verified" if after.posture == expected else "failed"


class _KeyCheck(NamedTuple):
    verdict: Verdict
    miss: GoalMiss | None = None  # set when a measured key failed


def _yaw(yd: YawDelta, params: dict[str, Any], before: RobotState | None, after: RobotState) -> _KeyCheck:
    if before is None or before.imu_rpy is None or after.imu_rpy is None:
        return _KeyCheck("unavailable")
    delta = math.degrees(after.imu_rpy[2] - before.imu_rpy[2])
    sign = YAW_SIGN[params[yd.direction_param]]
    expected = sign * params[yd.param]
    if abs(math.remainder(delta - expected, 360.0)) <= yd.tolerance_deg:
        return _KeyCheck("verified")
    # degrees in the requested direction, taken modulo 360 nearest half the angle (dispatcher/docs/loop-and-context.md)
    half = params[yd.param] / 2
    turned = half + math.remainder(sign * delta - half, 360.0)
    return _KeyCheck("failed", GoalMiss(key="yaw_delta", measured=turned, expected=params[yd.param]))


def _position(pd: PositionDelta, params: dict[str, Any], before: RobotState | None, after: RobotState) -> _KeyCheck:
    if before is None or before.position is None or after.position is None:
        return _KeyCheck("unavailable")
    moved = math.hypot(after.position[0] - before.position[0], after.position[1] - before.position[1])
    if abs(moved - params[pd.param]) <= pd.tolerance_m:
        return _KeyCheck("verified")
    return _KeyCheck("failed", GoalMiss(key="position_delta", measured=moved, expected=params[pd.param]))


def _goal_key(key: str, expect: Expectation, params: dict[str, Any], response: SkillResponse) -> _KeyCheck:
    after = response.state_after
    assert after is not None
    match key:
        case "posture" if expect.posture is not None:
            return _KeyCheck(_posture(expect.posture, after))
        case "mode" if expect.mode is not None:
            return _KeyCheck(
                "unavailable" if after.mode is None else "verified" if after.mode == expect.mode else "failed"
            )
        case "yaw_delta" if expect.yaw_delta is not None:
            return _yaw(expect.yaw_delta, params, response.state_before, after)
        case "position_delta" if expect.position_delta is not None:
            return _position(expect.position_delta, params, response.state_before, after)
        case _:  # a key this module does not measure is never passed as verified
            return _KeyCheck("unavailable")


class GoalCheck(NamedTuple):
    verdict: Verdict
    misses: list[GoalMiss]  # the measured keys that failed, in key order


def check_goal(expect: Expectation | None, params: dict[str, Any], response: SkillResponse | None) -> GoalCheck:
    """Whether the step reached its declared goal (contract/docs/contract.md); every given key must hold."""
    if expect is None:
        return GoalCheck("unverified", [])
    if response is None:
        return GoalCheck("unavailable", [])
    if expect.self_reported:
        return GoalCheck("verified" if response.status == "ok" else "failed", [])
    if response.state_after is None:
        return GoalCheck("unavailable", [])
    checks = [_goal_key(key, expect, params, response) for key in sorted(expect.model_fields_set)]
    verdicts = [c.verdict for c in checks]
    if "failed" in verdicts:
        return GoalCheck("failed", [c.miss for c in checks if c.miss is not None])
    return GoalCheck("unavailable" if not verdicts or "unavailable" in verdicts else "verified", [])


def verify(
    expect: Expectation | None, params: dict[str, Any], response: SkillResponse | None, *, ok: bool
) -> Verification:
    """One verdict for a step with outcome ``ok``: a detected fault forces ``failed``; without ``state_after``
    nothing is ``verified``. Any other outcome gets fault detection only and no verdict."""
    faults = detect_faults(response)
    if not ok:
        return Verification(None, faults or [], [])
    if faults:
        return Verification("failed", faults, [])
    goal = check_goal(expect, params, response)
    if faults is None and goal.verdict != "failed":  # fault detection could not run
        return Verification("unavailable", [], [])
    return Verification(goal.verdict, [], goal.misses)
