"""Skill policy (contract/docs/contract.md)."""

from __future__ import annotations

from contract.policy import MotionCost, SkillPolicy


def test_motion_cost_coerces_ints_to_floats():
    cost = MotionCost(distance_m=1, rotation_deg=90)
    assert isinstance(cost.distance_m, float) and isinstance(cost.rotation_deg, float)


def test_policy_constant_values():
    policy = SkillPolicy(name="stand", timeout=5.0)
    assert policy.timeout_s({}) == 5.0
    assert policy.motion_cost({}) == MotionCost()


def test_policy_callables_receive_params():
    policy = SkillPolicy(
        name="walk",
        timeout=lambda p: p["distance_m"] * 2,
        cost=lambda p: MotionCost(distance_m=p["distance_m"]),
    )
    assert policy.timeout_s({"distance_m": 3}) == 6
    assert policy.motion_cost({"distance_m": 3}) == MotionCost(distance_m=3.0)
