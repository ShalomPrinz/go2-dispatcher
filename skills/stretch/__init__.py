"""Skill `stretch`: the entrypoint package; the code is in skill.py, this system's settings in settings.py
(skills/docs/skills.md)."""

from skills.stretch.settings import POLICY, main
from skills.stretch.skill import body

__all__ = ["POLICY", "body", "main"]
