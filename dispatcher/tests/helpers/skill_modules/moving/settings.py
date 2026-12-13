"""Settings of the moving test skill."""

from contract.policy import MotionCost, SkillPolicy

POLICY = SkillPolicy(name="demo", timeout=5.0, cost=lambda p: MotionCost(distance_m=p["speed"]))
