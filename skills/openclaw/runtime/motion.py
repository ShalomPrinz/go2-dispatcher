"""Motion in the skill's own process (skills/openclaw/docs/openclaw.md): walk and turn as timed open-loop Move
through the avoid client, after the avoidance guard, then StopMove; the actions on the sport client."""

from __future__ import annotations

import sys
import time
from collections.abc import Sequence

from services.sdk import clients
from services.sdk.constants import CMD_PERIOD_S

from . import stop
from .dds import init_dds
from .interface import ErrorCode, SkillOutcome, Velocity


def _timing(t: float) -> dict:
    return {"exec_ms": round((time.monotonic() - t) * 1000.0, 3)}


def move_toward(
    velocity: Velocity,
    nominal_s: float,
    observations: dict,
    *,
    yaw_rad: float | None = None,
    distance_m: float | None = None,
) -> SkillOutcome:
    """Move at ``velocity`` every CMD_PERIOD_S for ``nominal_s``, then StopMove; the target is not measured, so
    the response has closed_loop false and walked_m or turned_deg null. Moves only with avoidance confirmed on."""
    del distance_m  # open loop: the time alone sets the move
    ticks = round(nominal_s / CMD_PERIOD_S)
    obs = {**observations, "closed_loop": False, ("turned_deg" if yaw_rad is not None else "walked_m"): None}
    t = time.monotonic()
    init_dds()
    sport, avoid = clients.sport_client(), clients.avoid_client()
    sent, move_ret = 0, 0
    try:
        refused = clients.require_avoidance(avoid)
        stop.check()  # the SDK can swallow a SIGTERM during the guard
        if refused is not None:
            message = f"{refused}; the robot did not move"
            return SkillOutcome.error(ErrorCode.MOTION_REJECTED, message, observations=obs, timing=_timing(t))
        try:
            while sent < ticks:
                move_ret = avoid.Move(*velocity)
                if move_ret != 0:
                    break
                sent += 1
                time.sleep(CMD_PERIOD_S)
        finally:
            stop_ret = sport.StopMove()
    finally:
        restore_ret = avoid.UseRemoteCommandFromApi(False)  # the remote gets its commands back
        if restore_ret != 0:
            print(f"UseRemoteCommandFromApi(False) returned {restore_ret}", file=sys.stderr, flush=True)
    obs.update(duration_s=round(sent * CMD_PERIOD_S, 3), sdk_ret=move_ret or stop_ret)
    failed = [f"{call} returned {ret}" for call, ret in (("Move", move_ret), ("StopMove", stop_ret)) if ret != 0]
    if failed:
        return SkillOutcome.error(ErrorCode.SDK_ERROR, "; ".join(failed), observations=obs, timing=_timing(t))
    return SkillOutcome.ok(observations=obs, timing=_timing(t))


def single_action(call: str, settle_s: float) -> SkillOutcome:
    """Run ``call`` (a SportClient method), then wait ``settle_s`` so state_after is read at rest."""
    return actions((call,), settle_s)


def actions(calls: Sequence[str], settle_s: float) -> SkillOutcome:
    """Run ``calls`` in order; the first non-zero code ends the sequence as sdk_error naming that call. On success
    wait ``settle_s`` once, after the last call."""
    t = time.monotonic()
    init_dds()
    sport = clients.sport_client()
    ret = 0
    for call in calls:
        stop.check()
        ret = getattr(sport, call)()
        if ret != 0:
            return SkillOutcome.error(
                ErrorCode.SDK_ERROR, f"{call} returned {ret}", observations={"sdk_ret": ret}, timing=_timing(t)
            )
    time.sleep(settle_s)
    return SkillOutcome.ok(observations={"sdk_ret": ret}, timing=_timing(t))
