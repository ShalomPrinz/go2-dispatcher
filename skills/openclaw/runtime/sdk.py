"""The SDK in the skill's own process (skills/openclaw/docs/openclaw.md): DDS init, the sport and avoid clients,
the obstacle-avoidance guard and one state read. SDK imports are inside functions."""

from __future__ import annotations

import functools
import math
import threading
import time
from typing import Any

from .values import (
    AVOID_SWITCH_WAIT_S,
    NETWORK_INTERFACE,
    POSTURE_SITTING_MAX_M,
    POSTURE_STANDING_MIN_M,
    SPORT_CLIENT_TIMEOUT_S,
    SPORT_STATE_TOPIC,
    STATE_WAIT_S,
)

DDS_DOMAIN_ID = 0
SUBSCRIBER_QUEUE_LEN = 10


@functools.cache
def init_dds() -> None:
    from unitree_sdk2py.core.channel import ChannelFactoryInitialize

    ChannelFactoryInitialize(DDS_DOMAIN_ID, NETWORK_INTERFACE)


@functools.cache
def sport_client() -> Any:
    init_dds()
    from unitree_sdk2py.go2.sport.sport_client import SportClient

    client = SportClient()
    client.SetTimeout(SPORT_CLIENT_TIMEOUT_S)
    client.Init()
    return client


@functools.cache
def avoid_client() -> Any:
    init_dds()
    from unitree_sdk2py.go2.obstacles_avoid.obstacles_avoid_client import ObstaclesAvoidClient

    client = ObstaclesAvoidClient()
    client.SetTimeout(SPORT_CLIENT_TIMEOUT_S)
    client.Init()
    return client


def _avoidance_on(avoid: Any) -> bool:
    code, enabled = avoid.SwitchGet()
    return code == 0 and enabled is True


def require_avoidance(avoid: Any) -> str | None:
    """Confirm obstacle avoidance on (switching it on and waiting if off), then take the remote's commands for the
    API, as the robot service does at its start; None, or why the move must not run."""
    if not _avoidance_on(avoid):
        ret = avoid.SwitchSet(True)
        if ret != 0:
            return f"obstacle avoidance is off and SwitchSet(True) returned {ret}"
        time.sleep(AVOID_SWITCH_WAIT_S)
        if not _avoidance_on(avoid):
            return "obstacle avoidance is not confirmed on after SwitchSet(True)"
    ret = avoid.UseRemoteCommandFromApi(True)
    return None if ret == 0 else f"UseRemoteCommandFromApi(True) returned {ret}"


class _StateSource:
    """The latest rt/sportmodestate message and its count; put() is the subscriber callback."""

    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._msg: Any = None
        self.seq = 0
        self._subscriber: Any = None

    def put(self, msg: Any) -> None:
        with self._cond:
            self._msg, self.seq = msg, self.seq + 1
            self._cond.notify_all()

    def read(self) -> dict:
        """A message that arrived after this call, within STATE_WAIT_S, as a state dict."""
        min_seq = self.seq + 1
        if self._subscriber is None:
            init_dds()
            from unitree_sdk2py.core.channel import ChannelSubscriber
            from unitree_sdk2py.idl.unitree_go.msg.dds_ import SportModeState_

            self._subscriber = ChannelSubscriber(SPORT_STATE_TOPIC, SportModeState_)
            self._subscriber.Init(self.put, SUBSCRIBER_QUEUE_LEN)
        with self._cond:
            if not self._cond.wait_for(lambda: self.seq >= min_seq, STATE_WAIT_S):
                raise TimeoutError(f"no {SPORT_STATE_TOPIC} message within {STATE_WAIT_S:g}s")
            return state_from_msg(self._msg, self.seq)


_state = _StateSource()


def read_state() -> dict:
    return _state.read()


def _float(v: Any) -> float | None:
    try:
        f = float(v.item() if hasattr(v, "item") else v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _int(v: Any) -> int | None:
    f = _float(v)
    return None if f is None or isinstance(v, bool) else int(f)


def _floats(v: Any, n: int) -> list[float] | None:
    try:
        items = [_float(x) for x in list(v)[:n]]
    except TypeError:
        return None
    floats = [x for x in items if x is not None]
    return floats if len(floats) == n else None


def _posture(body_height: float | None) -> str:
    if body_height is None:
        return "unknown"
    if body_height < POSTURE_SITTING_MAX_M:
        return "sitting"
    return "standing" if body_height >= POSTURE_STANDING_MIN_M else "unknown"


def state_from_msg(msg: Any, seq: int) -> dict:
    """The response's state fields that rt/sportmodestate gives (contract/docs/contract.md), posture by the
    robot's rule (services/robot/docs/robot.md)."""
    body_height = _float(getattr(msg, "body_height", None))
    return {
        "t": time.time(),
        "backend": "real",
        "posture": _posture(body_height),
        "mode": _int(getattr(msg, "mode", None)),
        "gait_type": _int(getattr(msg, "gait_type", None)),
        "body_height": body_height,
        "position": _floats(getattr(msg, "position", None), 3),
        "velocity": _floats(getattr(msg, "velocity", None), 3),
        "yaw_speed": _float(getattr(msg, "yaw_speed", None)),
        "imu_rpy": _floats(getattr(getattr(msg, "imu_state", None), "rpy", None), 3),
        "error_code": _int(getattr(msg, "error_code", None)),
        "seq": seq,
    }
