"""What a walk or turn asks for (services/sdk/docs/sdk.md): the measured change it stops at, its time cap and its
open-loop lead time. Standard library only: the robot service's client surface and the skills import it."""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True, kw_only=True)
class MoveTarget:
    """A ``move``'s stop condition, read from the state each tick; exactly one of ``yaw_rad`` (the yaw change in
    radians, signed, CCW +) and ``distance_m`` (the planar distance from the start position, > 0, direction not
    checked) is set. ``lead_s``: the start-ramp time added when no fresh reading is available at the start and the
    move runs open loop."""

    lead_s: float
    yaw_rad: float | None = None
    distance_m: float | None = None

    def __post_init__(self) -> None:
        if (self.yaw_rad is None) == (self.distance_m is None):
            raise ValueError("a MoveTarget sets exactly one of yaw_rad and distance_m")

    def observations(self, change: float | None) -> dict:
        """The skill response's fields for the measured ``change`` at the stop (radians or metres, None after a
        fallback to open loop): ``closed_loop`` and ``turned_deg`` (unsigned) or ``walked_m``."""
        if self.yaw_rad is not None:
            turned = None if change is None else round(math.degrees(abs(change)), 1)
            return {"closed_loop": change is not None, "turned_deg": turned}
        return {"closed_loop": change is not None, "walked_m": None if change is None else round(change, 2)}


@dataclass(frozen=True)
class CappedMove:
    """A skill's ``move`` toward a target: capped at nominal seconds x ``cap_factor`` + ``cap_s``; ``lead_s`` is the
    target's open-loop start-ramp time (skills/docs/skills.md)."""

    cap_factor: float
    cap_s: float
    lead_s: float

    def cap(self, nominal_s: float) -> float:
        return nominal_s * self.cap_factor + self.cap_s
