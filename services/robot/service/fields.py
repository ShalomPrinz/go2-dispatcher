"""The fields of a request (services/robot/docs/service.md#robot-service), checked and typed; a ValueError here is the
service's bad_request."""

from __future__ import annotations

import math

from services.robot import protocol
from services.sdk.target import MoveTarget


def number(request: dict, key: str) -> float:
    value = request.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not (math.isfinite(value) and value >= 0):
        raise ValueError(f"{key} must be a finite number >= 0, got {value!r}")
    return float(value)


def finite(request: dict, key: str) -> float:
    value = request.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{key} must be a finite number, got {value!r}")
    return float(value)


def timeout(request: dict, key: str) -> float:
    value = number(request, key)
    if value > protocol.MAX_TIMEOUT_S:
        raise ValueError(f"{key} must be at most {protocol.MAX_TIMEOUT_S:g}, got {value!r}")
    return value


def move_target(request: dict) -> MoveTarget | None:
    target = request.get("target")
    if target is None:
        return None
    keys = set(target) if isinstance(target, dict) else set()
    if keys not in ({"yaw_rad", "lead_s"}, {"distance_m", "lead_s"}):
        raise ValueError(f"target must be an object with lead_s and one of yaw_rad and distance_m, got {target!r}")
    lead_s = number(target, "lead_s")
    if "yaw_rad" in target:
        return MoveTarget(yaw_rad=finite(target, "yaw_rad"), lead_s=lead_s)
    distance = number(target, "distance_m")
    if distance <= 0:
        raise ValueError(f"distance_m must be > 0, got {distance!r}")
    return MoveTarget(distance_m=distance, lead_s=lead_s)


def min_seq(request: dict) -> int | None:
    value = request.get("min_seq")
    if value is not None and (isinstance(value, bool) or not isinstance(value, int)):
        raise ValueError(f"min_seq must be an integer or null, got {value!r}")
    return value
