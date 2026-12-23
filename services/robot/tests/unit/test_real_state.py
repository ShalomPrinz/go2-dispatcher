"""Real-robot state mapping from a SportModeState message (services/robot/docs/robot.md). Pure code,
importable without the SDK; the posture the model sees in the study comes from it."""

from __future__ import annotations

import math
from dataclasses import asdict
from types import SimpleNamespace

import pytest

from contract.schema import ObstacleDistances
from services.robot.backends import real
from services.robot.backends.real import (
    RANGE_INFO_MAX_M,
    RANGE_INFO_STALE_S,
    RangeInfoSource,
)
from services.sdk.state import POSTURE_STANDING_MIN_M, derive_posture


def msg(**overrides):
    fields = dict(
        mode=1,
        gait_type=0,
        body_height=POSTURE_STANDING_MIN_M,
        position=[1.0, 2.0, 0.3],
        velocity=[0.0, 0.0, 0.0],
        yaw_speed=0.0,
        imu_state=SimpleNamespace(rpy=[0.0, 0.0, 0.1]),
        error_code=0,
    )
    fields.update(overrides)
    return SimpleNamespace(**fields)


class Item:
    """numpy-like scalar."""

    def __init__(self, v):
        self.v = v

    def item(self):
        return self.v


class Value:
    """ctypes-like scalar."""

    def __init__(self, v):
        self.value = v


def range_info(*xyz, clock=None):
    """A RangeInfoSource holding one point [x front, y left, z right]."""
    source = RangeInfoSource(clock) if clock else RangeInfoSource()
    source.put(SimpleNamespace(point=SimpleNamespace(x=xyz[0], y=xyz[1], z=xyz[2])))
    return source


def test_full_message_maps():
    state = real.state_from_msg(msg(), range_info(0.75, 0.4, Item(0.65)))
    assert (state.backend, state.posture) == ("real", "standing")
    assert state.position == [1.0, 2.0, 0.3]
    assert state.imu_rpy == [0.0, 0.0, 0.1]
    assert (state.mode, state.error_code) == (1, 0)
    assert state.obstacle_m == ObstacleDistances(front=0.75, left=0.4, right=0.65)
    assert state.range_info_raw == [0.75, 0.4, 0.65]


def test_range_info_unknowns_are_none_and_raw_is_kept():
    state = real.state_from_msg(msg(), range_info(0.0, math.nan, RANGE_INFO_MAX_M + 1))
    assert state.obstacle_m == ObstacleDistances()
    assert state.range_info_raw == [0.0, None, RANGE_INFO_MAX_M + 1]  # NaN has no JSON form
    assert real.state_from_msg(msg(), range_info(-1.0, 1.0, RANGE_INFO_MAX_M)).obstacle_m == ObstacleDistances(
        left=1.0, right=RANGE_INFO_MAX_M
    )


def test_range_info_stale_or_missing_gives_null_everywhere():
    now = [0.0]
    source = range_info(0.5, 0.5, 0.5, clock=lambda: now[0])
    assert real.state_from_msg(msg(), source).obstacle_m == ObstacleDistances(front=0.5, left=0.5, right=0.5)
    now[0] = RANGE_INFO_STALE_S + 0.01
    stale = real.state_from_msg(msg(), source)
    assert (stale.obstacle_m, stale.range_info_raw) == (None, None)
    for none in (real.state_from_msg(msg()), real.state_from_msg(msg(), RangeInfoSource())):
        assert (none.obstacle_m, none.range_info_raw) == (None, None)


def test_missing_attributes_are_none():
    state = real.state_from_msg(SimpleNamespace())
    assert state.posture == "unknown"
    assert all(v is None for k, v in asdict(state).items() if k not in ("t", "backend", "posture"))


@pytest.mark.parametrize(
    "field, value",
    [
        ("body_height", math.nan),
        ("position", [1.0, math.nan, 0.3]),
        ("position", [1.0, 2.0]),
        ("velocity", None),
        ("mode", math.inf),
        ("mode", "walk"),
        ("yaw_speed", "fast"),
    ],
    ids=["nan_height", "nan_in_list", "short_list", "none_list", "inf_int", "text_int", "text_float"],
)
def test_bad_values_become_none(field, value):
    assert getattr(real.state_from_msg(msg(**{field: value})), field) is None


@pytest.mark.parametrize("value, expected", [("3.0", 3), (3.7, 3), (True, 1), (Item(True), 1), (2**53 + 1, 2**53 + 1)])
def test_an_integer_field_reads_anything_that_is_a_number(value, expected):
    assert real.state_from_msg(msg(mode=value)).mode == expected


def test_numpy_and_ctypes_scalars():
    state = real.state_from_msg(
        msg(body_height=Item(POSTURE_STANDING_MIN_M), mode=Value(2), position=[Item(1.0), Value(2.0), 3])
    )
    assert state.body_height == POSTURE_STANDING_MIN_M
    assert state.posture == "standing"
    assert state.mode == 2
    assert state.position == [1.0, 2.0, 3.0]


@pytest.mark.parametrize(
    "height, expected",
    [
        (0.1499, "sitting"),
        (0.15, "unknown"),
        (0.2199, "unknown"),
        (0.22, "standing"),
        (None, "unknown"),
    ],
)
def test_thresholds(height, expected):
    assert derive_posture(height, None) == expected


def test_mode_is_ignored_in_v1():
    assert derive_posture(0.32, 1) == derive_posture(0.32, 7) == "standing"
    assert derive_posture(None, 1) == "unknown"
