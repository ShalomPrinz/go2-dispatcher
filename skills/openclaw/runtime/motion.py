"""Motion in the skill's own process (skills/openclaw/docs/openclaw.md): walk and turn send Move
through the avoid client, after the avoidance guard, until services.sdk.move says the move is over, then StopMove; the
actions run on the sport client."""

from __future__ import annotations

import sys
import time
from collections.abc import Sequence

from services.sdk import clients
from services.sdk.constants import CMD_PERIOD_S
from services.sdk.move import MoveEnd
from services.sdk.target import CappedMove, MoveTarget

from . import stop
from .dds import init_dds
from .interface import ErrorCode, SkillOutcome, Velocity
from .state import latest_pose


def _timing(t: float) -> dict:
    return {"exec_ms": round((time.monotonic() - t) * 1000.0, 3)}


def _log(text: str) -> None:
    print(text, file=sys.stderr, flush=True)


def move_toward(
    capped: CappedMove,
    velocity: Velocity,
    nominal_s: float,
    observations: dict,
    *,
    yaw_rad: float | None = None,
    distance_m: float | None = None,
) -> SkillOutcome:
    """Move at ``velocity`` every CMD_PERIOD_S to the target given by ``yaw_rad`` or ``distance_m``, with the skill's
    cap and lead time in ``capped``, then StopMove; the stop rule is the robot service's (services/sdk/move.py). Moves
    only with avoidance confirmed on."""
    target = MoveTarget(lead_s=capped.lead_s, yaw_rad=yaw_rad, distance_m=distance_m)
    t = time.monotonic()
    init_dds()
    sport, avoid = clients.sport_client(), clients.avoid_client()
    move_ret = 0
    try:
        refused = clients.require_avoidance(avoid)
        stop.check()  # the SDK can swallow a SIGTERM during the guard
        if refused is not None:
            message = f"{refused}; the robot did not move"
            return SkillOutcome.error(ErrorCode.MOTION_REJECTED, message, observations=observations, timing=_timing(t))
        end = MoveEnd(*velocity, capped.cap(nominal_s), target, latest_pose, _log)
        try:
            while True:
                move_ret = avoid.Move(*velocity)
                if move_ret != 0:
                    break
                time.sleep(CMD_PERIOD_S)
                if end.reached():
                    break
        finally:
            stop_ret = sport.StopMove()
    finally:
        restore_ret = avoid.UseRemoteCommandFromApi(False)  # the remote gets its commands back
        if restore_ret != 0:
            _log(f"UseRemoteCommandFromApi(False) returned {restore_ret}")
    obs = {
        **observations,
        "duration_s": end.commanded_s,
        "sdk_ret": move_ret or stop_ret,
        **target.observations(end.change),
    }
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
