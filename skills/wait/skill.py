"""Skill: stay still for a number of seconds, ending early on the step's wake_on (skills/docs/skills.md). Never
moves."""

from __future__ import annotations

from skills.runtime import SkillOutcome, wait


def body(params: dict) -> SkillOutcome:
    return wait(float(params["seconds"]))
