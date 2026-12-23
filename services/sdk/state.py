"""rt/sportmodestate messages as plain state fields (services/robot/docs/robot.md#state-sampling), with the posture
rule. Standard library only."""

from __future__ import annotations

import math
import time
from typing import Any, Literal

POSTURE_SITTING_MAX_M = 0.15  # (tunable, services/robot/docs/robot.md)
POSTURE_STANDING_MIN_M = 0.22  # (tunable, services/robot/docs/robot.md)


def _plain(v: Any) -> Any:
    """numpy / ctypes scalar -> plain Python number."""
    if hasattr(v, "item"):
        v = v.item()
    if hasattr(v, "value") and not isinstance(v, (int, float)):
        v = v.value
    return v


def to_float(v: Any) -> float | None:
    try:
        f = float(_plain(v))
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _int(v: Any) -> int | None:
    """Anything int() or float() reads: 3, 3.7, "3", "3.0", True."""
    v = _plain(v)
    try:
        return int(v)
    except (TypeError, ValueError, OverflowError):
        f = to_float(v)  # text such as "3.0"; None for NaN and infinity
        return None if f is None else int(f)


def _floats(v: Any, n: int) -> list[float] | None:
    """A list of n finite floats, else None (one bad element nulls the whole list)."""
    if v is None:
        return None
    try:
        items = [to_float(x) for x in list(v)[:n]]
    except TypeError:
        return None
    floats = [x for x in items if x is not None]
    return floats if len(floats) == n else None


def derive_posture(body_height: float | None, mode: int | None) -> Literal["standing", "sitting", "unknown"]:
    """The single posture rule (services/robot/docs/robot.md): body_height < SITTING_MAX -> "sitting";
    >= STANDING_MIN -> "standing"; otherwise or None -> "unknown". `mode` is unused in v1."""
    del mode  # unused in v1 (services/robot/docs/robot.md)
    if body_height is None:
        return "unknown"
    if body_height < POSTURE_SITTING_MAX_M:
        return "sitting"
    if body_height >= POSTURE_STANDING_MIN_M:
        return "standing"
    return "unknown"


def fields(msg: Any) -> dict[str, Any]:
    """The state fields this topic gives, named as in the response's state (contract/docs/contract.md); a missing or
    bad value is None."""
    body_height = to_float(getattr(msg, "body_height", None))
    mode = _int(getattr(msg, "mode", None))
    return {
        "t": time.time(),
        "backend": "real",
        "posture": derive_posture(body_height, mode),
        "mode": mode,
        "gait_type": _int(getattr(msg, "gait_type", None)),
        "body_height": body_height,
        "position": _floats(getattr(msg, "position", None), 3),
        "velocity": _floats(getattr(msg, "velocity", None), 3),
        "yaw_speed": to_float(getattr(msg, "yaw_speed", None)),
        "imu_rpy": _floats(getattr(getattr(msg, "imu_state", None), "rpy", None), 3),
        "error_code": _int(getattr(msg, "error_code", None)),
    }
