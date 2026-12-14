"""Skill policies: timeouts cover the commanded motion and the SDK reply waits, motion costs
(contract/docs/contract.md)."""

from __future__ import annotations

import math

import pytest

from contract.policy import MotionCost
from dispatcher.registry import Registry
from dispatcher.tests.helpers import BUILTIN_SKILLS_DIR
from services.robot import protocol, read_state, stop_move
from skills import detect_object, sit, stand, stretch, turn, walk
from skills.runtime import motion
from skills.sit import skill as sit_skill
from skills.stand import skill as stand_skill
from skills.stretch import skill as stretch_skill
from skills.turn import settings as turn_settings
from skills.turn import skill as turn_skill
from skills.walk import skill as walk_skill

REGISTRY = Registry.load(BUILTIN_SKILLS_DIR)


def max_params(name: str) -> dict:
    """Each param at its registry maximum (enums: first value)."""
    out = {}
    for pname, spec in REGISTRY[name].params.items():
        out[pname] = spec.max if spec.max is not None else (spec.values or ("chair",))[0]
    return out


# Commanded motion time plus settle wait, from the skills' own constants.
MOTION_S = {
    "walk": lambda p: p["distance_m"] / walk_skill.VELOCITY_MPS,
    "turn": lambda p: (
        math.radians(p["angle_deg"]) / turn_skill.YAW_RATE_RPS * turn_settings.CAP_FACTOR + turn_settings.CAP_S
    ),
    "sit": lambda p: sit_skill.SETTLE_S,
    "stand": lambda p: stand_skill.SETTLE_S,
    "stretch": lambda p: stretch_skill.SETTLE_S,
    "detect_object": lambda p: 0.0,
    "wait": lambda p: p["seconds"],
}


def test_policies_cover_catalog():
    assert sorted(MOTION_S) == REGISTRY.names()


def test_utility_policies_stay_out_of_registry():
    for module in (stop_move, read_state):
        assert module.POLICY.name == module.__name__.rpartition(".")[2]
        assert module.POLICY.name not in REGISTRY.names()
        assert module.POLICY.motion_cost({}) == MotionCost()


@pytest.mark.parametrize("name", sorted(MOTION_S))
def test_timeout_exceeds_motion_at_max_params(name):
    p = max_params(name)
    assert REGISTRY[name].policy.timeout_s(p) > MOTION_S[name](p)


def test_sport_client_timeouts_cover_a_lost_reply():
    """A lost SDK reply in the service ends as sdk_error, not a kill: overhead + one reply wait + motion or settle
    fits."""
    budget_s = motion.PROCESS_OVERHEAD_S + protocol.SPORT_CLIENT_TIMEOUT_S
    for name in ("walk", "turn", "sit", "stretch"):
        p = max_params(name)
        assert REGISTRY[name].policy.timeout_s(p) >= budget_s + MOTION_S[name](p), name
    assert stand.POLICY.timeout_s({}) >= budget_s + protocol.SPORT_CLIENT_TIMEOUT_S + stand_skill.SETTLE_S  # two calls
    assert stop_move.POLICY.timeout_s({}) >= budget_s + stop_move.SETTLE_S


def test_motion_costs():
    assert walk.POLICY.motion_cost({"direction": "forward", "distance_m": 1.5}) == MotionCost(distance_m=1.5)
    assert turn.POLICY.motion_cost({"direction": "left", "angle_deg": 90}) == MotionCost(rotation_deg=90)
    for mod in (sit, stand, stretch, detect_object):
        assert mod.POLICY.motion_cost({}) == MotionCost()
    assert detect_object.POLICY.context_observations == ("object_found", "angle_deg", "distance_m", "confidence")
