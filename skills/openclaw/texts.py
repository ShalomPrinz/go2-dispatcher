"""Fixed texts the model reads in the catalog (skills/openclaw/docs/openclaw.md): what the result's pose fields mean,
in every `SKILL.md`, and the open-loop texts, the Effect and Limits sections of `walk` and `turn`, which describe the
direct runtime's timed motion instead of this system's closed-loop stop."""

from __future__ import annotations

# The raw position and heading in the printed result, under How to run
RESULT_POSE = (
    "The result's `state_after` has `position` (x, y, z in metres) and `imu_rpy` "
    "(the third value is the heading in radians, left is positive)."
)

OPEN_LOOP_SECTIONS = {
    "walk": {
        "Effect": (
            "Moves forward, backward, or sideways at 0.6 m/s for the time the distance takes at that speed, "
            "then stops. Left and right are sideways steps; the heading does not change."
        ),
        "Limits": (
            "The walk is timed, not measured, so the distance covered may differ from distance_m: closed_loop is "
            "false and walked_m is null. A distance_m above the maximum fails without moving."
        ),
    },
    "turn": {
        "Effect": (
            "Turns in place at 2.0 rad/s for the time the angle takes at that rate, then stops. "
            "The position does not change."
        ),
        "Limits": (
            "The turn is timed, not measured, so the angle turned may differ from angle_deg: closed_loop is "
            "false and turned_deg is null. An angle_deg above the maximum fails without moving."
        ),
    },
}
