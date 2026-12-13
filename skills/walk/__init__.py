"""Skill `walk`: the entrypoint package; the code is in skill.py, this system's settings in settings.py
(skills/docs/skills.md)."""

from skills.walk.settings import POLICY, main
from skills.walk.skill import body

__all__ = ["POLICY", "body", "main"]
