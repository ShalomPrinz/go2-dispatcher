"""The state reads in the skill's own process (skills/openclaw/docs/openclaw.md)."""

from __future__ import annotations

import threading
from typing import Any

from services.sdk import channel, state
from services.sdk.constants import STATE_WAIT_S

from .dds import init_dds


class _StateSource:
    """The latest rt/sportmodestate message and its count; put() is the subscriber callback."""

    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._msg: Any = None
        self.seq = 0
        self._subscribed = False
        self._subscriber: Any = None  # kept referenced, so messages keep coming

    def put(self, msg: Any) -> None:
        with self._cond:
            self._msg, self.seq = msg, self.seq + 1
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


_source = _StateSource()


def read_state() -> dict:
    return _source.read()
