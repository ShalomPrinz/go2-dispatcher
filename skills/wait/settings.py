"""This system's settings of skill `wait`: POLICY (skills/docs/skills.md)."""

from __future__ import annotations

from contract import policy
from skills.runtime import runner, wake
from skills.runtime.motion import PROCESS_OVERHEAD_S
from skills.wait import skill


def timeout_s(params: dict) -> float:
    return PROCESS_OVERHEAD_S + float(params["seconds"]) + wake.REPLY_WAIT_S  # a check may run to the end


POLICY = policy.SkillPolicy(
    name="wait",
    timeout=timeout_s,
    context_observations=("woke_on", "angle_deg", "distance_m", "confidence", "waited_s", "wake_failed"),
)


def main() -> None:
    runner.run_skill(POLICY, skill.body)
