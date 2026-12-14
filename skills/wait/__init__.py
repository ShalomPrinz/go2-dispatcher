"""Skill `wait`: the entrypoint package; the code is in skill.py, this system's settings in settings.py
(skills/docs/skills.md)."""

from skills.wait.settings import POLICY, main
from skills.wait.skill import body

__all__ = ["POLICY", "body", "main"]
