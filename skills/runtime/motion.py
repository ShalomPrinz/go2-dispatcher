"""Shared helpers for the skills that move the robot (services/robot/docs/service.md): they ask the robot service for a
motion primitive with the step's lease token and turn its reply into a SkillOutcome. Skill processes never
touch DDS. Standard library, contract, robot's client surface and skills only."""

from __future__ import annotations

import math
import time
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import NamedTuple

from contract import backend
from contract.faults import STUB_ERR_INJECTED
from contract.runtime import SkillOutcome, ms_since
from contract.schema import ErrorCode, describe_exception
from services.robot import client as robot_client
from services.robot import protocol
from services.robot.client import Refused, ServiceUnavailable
from services.robot.protocol import MoveTarget
from skills.runtime import faults

PROCESS_OVERHEAD_S = 5.0  # process start + robot service connect + two state samples (tunable)
MOTION_BASE_S = PROCESS_OVERHEAD_S + protocol.SPORT_CLIENT_TIMEOUT_S  # plus one lost StopMove reply
MOTION_FACTOR = 1.5  # safety factor on commanded motion time (tunable)


class Velocity(NamedTuple):
    """Body-frame velocity for Move: m/s forward and left, rad/s counter-clockwise."""

    vx: float
    vy: float
    vyaw: float


def motion_timeout(motion_s: float) -> float:
    """Process timeout for a skill commanding ``motion_s`` seconds of motion."""
    return MOTION_BASE_S + MOTION_FACTOR * motion_s


@dataclass(frozen=True)
class CappedMove:
    """A ``move`` toward a target, capped at nominal seconds x ``cap_factor`` + ``cap_s``; ``lead_s`` is the
    target's open-loop start-ramp time (skills/docs/skills.md)."""

    cap_factor: float
    cap_s: float
    lead_s: float

    def cap(self, nominal_s: float) -> float:
        return nominal_s * self.cap_factor + self.cap_s

    def timeout(self, nominal_s: float) -> float:
        return motion_timeout(self.cap(nominal_s))


_capped_move: CappedMove | None = None  # the running skill's cap, set by run_skill


def use_capped_move(capped: CappedMove) -> None:
    """run_skill's hook: the cap and lead time ``move_toward`` applies in this process."""
    global _capped_move
    _capped_move = capped


def move_toward(
    velocity: Velocity,
    nominal_s: float,
    observations: dict,
    *,
    yaw_rad: float | None = None,
    distance_m: float | None = None,
) -> SkillOutcome:
    """``move`` to the target given by ``yaw_rad`` or ``distance_m``, capped by the skill's CappedMove;
    ``observations`` go before move's own."""
    if _capped_move is None:
        raise RuntimeError("move_toward needs the skill's CappedMove from run_skill")
    target = MoveTarget(lead_s=_capped_move.lead_s, yaw_rad=yaw_rad, distance_m=distance_m)
    outcome = move(velocity, _capped_move.cap(nominal_s), target)
    return replace(outcome, observations={**observations, **outcome.observations})


def _refused(e: Refused | ServiceUnavailable, obs: dict, timing: dict) -> SkillOutcome:
    robot_client.session.drop()
    if isinstance(e, ServiceUnavailable):
        code, message = ErrorCode.ROBOT_UNAVAILABLE, describe_exception(e)
    elif e.code == protocol.ERR_SDK_EXCEPTION:
        code, message = ErrorCode.EXCEPTION, e.message
    else:
        code, message = ErrorCode.MOTION_REJECTED, f"{e.code}: {e.message}"
    return SkillOutcome.error(code, message, observations=obs, timing=timing)


def _measured(target: MoveTarget | None, result: protocol.MoveResult) -> dict:
    if target is None:
        return {}
    if target.yaw_rad is not None:
        yaw = result.yaw_rad
        return {"closed_loop": yaw is not None, "turned_deg": None if yaw is None else round(math.degrees(abs(yaw)), 1)}
    d = result.distance_m
    return {"closed_loop": d is not None, "walked_m": None if d is None else round(d, 2)}


def _move_failed(result: protocol.MoveResult, measured: dict, timing: dict) -> SkillOutcome:
    msg = f"Move returned {result.move_ret}"
    if result.stop_ret != 0:
        msg += f"; StopMove returned {result.stop_ret}"
    obs = {"duration_s": result.duration_s, "sdk_ret": result.move_ret, **measured}
    return SkillOutcome.error(ErrorCode.SDK_ERROR, msg, observations=obs, timing=timing)


def move(velocity: Velocity, duration_s: float, target: MoveTarget | None = None) -> SkillOutcome:
    """Ask the robot service to command ``velocity`` for ``duration_s`` at its CMD_PERIOD_S, then StopMove; with
    ``target``, the service stops once it is reached and ``duration_s`` is the cap.

    Observations: ``duration_s`` (Moves sent x period), ``sdk_ret`` (the failing Move's code, else the
    StopMove's) and, with a target, ``closed_loop`` (False if the service fell back to open loop) and the measured
    change at the stop, None after a fallback: ``turned_deg`` (yaw, unsigned degrees) or ``walked_m`` (metres)."""
    if faults.injected_error():
        return _move_failed(protocol.MoveResult(0.0, STUB_ERR_INJECTED, 0), {}, timing={})
    t = time.monotonic()
    try:
        client = robot_client.session.client()
        result = client.move(*velocity, duration_s, token=robot_client.lease_token(), target=target)
    except (Refused, ServiceUnavailable) as e:
        return _refused(e, {}, {"exec_ms": ms_since(t)})
    timing = {"exec_ms": ms_since(t)}
    measured = _measured(target, result)
    if result.move_ret != 0:
        return _move_failed(result, measured, timing)
    obs = {"duration_s": result.duration_s, "sdk_ret": result.stop_ret, **measured}
    if result.stop_ret != 0:
        return SkillOutcome.error(
            ErrorCode.SDK_ERROR, f"StopMove returned {result.stop_ret}", observations=obs, timing=timing
        )
    return SkillOutcome.ok(observations=obs, timing=timing)


def _call_failed(call: str, ret: int, timing: dict) -> SkillOutcome:
    return SkillOutcome.error(
        ErrorCode.SDK_ERROR, f"{call} returned {ret}", observations={"sdk_ret": ret}, timing=timing
    )


def single_action(call: str, settle_s: float) -> SkillOutcome:
    """Ask the robot service to run ``call`` (one of protocol.ACTIONS); on success wait ``settle_s`` (via
    backend.sleep) so state_after is sampled after the motion ends."""
    return actions((call,), settle_s)


def actions(calls: Sequence[str], settle_s: float) -> SkillOutcome:
    """Run ``calls`` (each one of protocol.ACTIONS) in order; the first non-zero code ends the sequence as
    ``sdk_error`` naming that call. On success wait ``settle_s`` once, after the last call."""
    if calls and faults.injected_error():  # the first call fails; no calls, nothing to fail
        return _call_failed(calls[0], STUB_ERR_INJECTED, timing={})
    t = time.monotonic()
    ret = 0
    for call in calls:
        try:
            ret = robot_client.session.client().action(call, token=robot_client.lease_token())
        except (Refused, ServiceUnavailable) as e:
            return _refused(e, {}, {"exec_ms": ms_since(t)})
        if ret != 0:
            return _call_failed(call, ret, {"exec_ms": ms_since(t)})
    backend.sleep(settle_s)
    return SkillOutcome.ok(observations={"sdk_ret": ret}, timing={"exec_ms": ms_since(t)})
