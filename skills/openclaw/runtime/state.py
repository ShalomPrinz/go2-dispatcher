"""The state reads in the skill's own process (skills/openclaw/docs/openclaw.md)."""

from __future__ import annotations

import threading
import time
from typing import Any

from services.sdk import channel, state
from services.sdk.constants import STATE_WAIT_S
from services.sdk.move import Pose

from .dds import init_dds


class _StateSource:
    """The latest rt/sportmodestate message and its count; put() is the subscriber callback."""

    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._msg: Any = None
        self._rx_mono = 0.0  # time.monotonic() when the message arrived
        self.seq = 0
        self._subscribed = False
        self._subscriber: Any = None  # kept referenced, so messages keep coming

    def put(self, msg: Any) -> None:
        with self._cond:
            self._msg, self._rx_mono, self.seq = msg, time.monotonic(), self.seq + 1
            self._cond.notify_all()

    def read(self) -> dict:
        """A message that arrived after this call, within STATE_WAIT_S, as a state dict."""
        min_seq = self.seq + 1
        if not self._subscribed:
            init_dds()
            self._subscribed = True  # one attempt per process: after a failed one, state_after times out
            self._subscriber = channel.subscribe_state(self.put)
        with self._cond:
            if not self._cond.wait_for(lambda: self.seq >= min_seq, STATE_WAIT_S):
                raise TimeoutError(f"no {channel.SPORT_STATE_TOPIC} message within {STATE_WAIT_S:g}s")
            return {**state.fields(self._msg), "seq": self.seq}

    def latest(self) -> Pose | None:
        """The latest message's pose and its age, without waiting; None before the first message."""
        with self._cond:
            if self._msg is None:
                return None
            msg, age_s = self._msg, time.monotonic() - self._rx_mono
        fields = state.fields(msg)
        return Pose(fields["position"], fields["imu_rpy"], round(age_s * 1000.0, 3))


_source = _StateSource()


def read_state() -> dict:
    return _source.read()


def latest_pose() -> Pose | None:
    """The pose a move is measured on, from the subscription the state_before read opened."""
    return _source.latest()
