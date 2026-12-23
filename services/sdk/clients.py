"""The sport and obstacle-avoidance clients and the avoidance guard (services/sdk/docs/sdk.md); DDS is already
initialised."""

from __future__ import annotations

import time
from typing import Any

from services.sdk.constants import SPORT_CLIENT_TIMEOUT_S

AVOID_SWITCH_WAIT_S = (
    5.0  # Move is ignored for a while after a switch; unverified (tunable, services/robot/docs/robot.md)
)


def sport_client() -> Any:
    from unitree_sdk2py.go2.sport.sport_client import SportClient

    client = SportClient()
    client.SetTimeout(SPORT_CLIENT_TIMEOUT_S)
    client.Init()
    return client


def avoid_client() -> Any:
    from unitree_sdk2py.go2.obstacles_avoid.obstacles_avoid_client import ObstaclesAvoidClient

    client = ObstaclesAvoidClient()
    client.SetTimeout(SPORT_CLIENT_TIMEOUT_S)
    client.Init()
    return client


def _avoidance_on(avoid: Any) -> bool:
    code, enabled = avoid.SwitchGet()
    return code == 0 and enabled is True


def require_avoidance(avoid: Any) -> str | None:
    """Confirm avoidance is on (switching it on and waiting if it is off), then hand the remote's commands to the
    API; None, or why the robot must not move (services/robot/docs/robot.md#obstacle-avoidance)."""
    if not _avoidance_on(avoid):
        ret = avoid.SwitchSet(True)
        if ret != 0:
            return f"obstacle avoidance is off and SwitchSet(True) returned {ret}"
        time.sleep(AVOID_SWITCH_WAIT_S)
        if not _avoidance_on(avoid):
            return "obstacle avoidance is not confirmed on after SwitchSet(True)"
    ret = avoid.UseRemoteCommandFromApi(True)
    return None if ret == 0 else f"UseRemoteCommandFromApi(True) returned {ret}"
