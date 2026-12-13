"""Settings of the wrong_name test skill."""

from contract.policy import SkillPolicy

POLICY = SkillPolicy(name="other", timeout=5.0)
