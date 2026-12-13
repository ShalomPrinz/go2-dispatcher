"""Test skill `peek`: the entrypoint package; the code is in skill.py, the settings in settings.py."""

from tests.integration.alt_skills.peek.settings import POLICY, main
from tests.integration.alt_skills.peek.skill import body

__all__ = ["POLICY", "body", "main"]
