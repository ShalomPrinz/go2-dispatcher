"""Test skill `spin`: the entrypoint package; the code is in skill.py, the settings in settings.py."""

from tests.integration.alt_skills.spin.settings import POLICY, main
from tests.integration.alt_skills.spin.skill import body

__all__ = ["POLICY", "body", "main"]
