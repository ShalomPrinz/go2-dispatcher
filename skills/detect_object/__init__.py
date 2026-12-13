"""Skill `detect_object`: the entrypoint package; the code is in skill.py, this system's settings in settings.py
(skills/docs/skills.md)."""

from skills.detect_object.settings import POLICY, main
from skills.detect_object.skill import body

__all__ = ["POLICY", "body", "main"]
