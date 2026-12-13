"""Settings of the peek test skill: detect_object's, under another name."""

from __future__ import annotations

from dataclasses import replace

from skills.detect_object import settings as detect_object
from skills.runtime import runner
from tests.integration.alt_skills.peek.skill import body

POLICY = replace(detect_object.POLICY, name="peek")


def main() -> None:
    runner.run_skill(POLICY, body)
