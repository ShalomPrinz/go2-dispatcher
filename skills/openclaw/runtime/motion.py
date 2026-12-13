"""Motion in the skill's own process (skills/openclaw/docs/openclaw.md). Placeholder until the direct runtime
is built."""

from __future__ import annotations

from collections.abc import Sequence

from .interface import SkillOutcome, Velocity


def move_toward(
    velocity: Velocity,
    nominal_s: float,
    observations: dict,
    *,
    yaw_rad: float | None = None,
    distance_m: float | None = None,
) -> SkillOutcome:
    raise NotImplementedError("direct runtime not built yet")


def single_action(call: str, settle_s: float) -> SkillOutcome:
    raise NotImplementedError("direct runtime not built yet")


def actions(calls: Sequence[str], settle_s: float) -> SkillOutcome:
    raise NotImplementedError("direct runtime not built yet")
