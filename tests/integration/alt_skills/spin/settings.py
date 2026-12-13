"""Settings of the spin test skill: turn's, under another name."""

from __future__ import annotations

from dataclasses import replace

from skills.runtime import runner
from skills.turn import settings as turn
from tests.integration.alt_skills.spin.skill import body

POLICY = replace(turn.POLICY, name="spin")


def main() -> None:
    runner.run_skill(POLICY, body, capped_move=turn.MOVE)
