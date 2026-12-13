"""run_skill, the main() of a catalog skill (skills/openclaw/docs/openclaw.md). Placeholder until the direct
runtime is built."""

from __future__ import annotations

from collections.abc import Callable
from typing import NoReturn

from .interface import SkillOutcome


def run_skill(name: str, body: Callable[[dict], SkillOutcome]) -> NoReturn:
    raise NotImplementedError("direct runtime not built yet")
