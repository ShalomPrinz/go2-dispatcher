"""DDS init, once per skill process, on the interface the generator wrote in (skills/openclaw/docs/openclaw.md)."""

from __future__ import annotations

import functools

from services.sdk import channel

from .values import NETWORK_INTERFACE


@functools.cache
def init_dds() -> None:
    channel.init(NETWORK_INTERFACE)
