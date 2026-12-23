"""The result of looking for one target (services/vision/docs/vision.md). Standard library only: the vision service's
client surface imports it."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class DetectResult:
    found: bool
    angle_deg: float | None = None  # degrees from the camera axis to the box centre, positive left, 0 in the dead zone
    distance_m: float | None = None  # metres along the floor from the lens; null at or above the horizon
    confidence: float | None = None
