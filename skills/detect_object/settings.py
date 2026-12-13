"""This system's settings of skill `detect_object`: POLICY (skills/docs/skills.md)."""

from __future__ import annotations

from contract import policy
from skills.detect_object import skill
from skills.runtime import runner
from skills.runtime.motion import PROCESS_OVERHEAD_S

TIMEOUT_S = PROCESS_OVERHEAD_S + skill.REPLY_WAIT_S  # the detector is loaded by the vision service, not here

POLICY = policy.SkillPolicy(
    name="detect_object",
    timeout=TIMEOUT_S,
    context_observations=("object_found", "angle_deg", "distance_m", "confidence"),
)


def main() -> None:
    runner.run_skill(POLICY, skill.body)
