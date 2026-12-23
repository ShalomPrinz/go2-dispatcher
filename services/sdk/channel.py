"""DDS init and topic subscriptions (services/sdk/docs/sdk.md). The caller initialises DDS once per process, before
anything else in this package touches the robot, and maps the messages itself."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

DDS_DOMAIN_ID = 0
SUBSCRIBER_QUEUE_LEN = 10
SPORT_STATE_TOPIC = "rt/sportmodestate"


def init(interface: str) -> None:
    """ChannelFactoryInitialize on the network ``interface``."""
    from unitree_sdk2py.core.channel import ChannelFactoryInitialize

    ChannelFactoryInitialize(DDS_DOMAIN_ID, interface)


def subscribe(topic: str, msg_type: Any, on_message: Callable[[Any], None]) -> Any:
    """Call ``on_message`` with each raw message on ``topic``; keep the returned subscriber alive."""
    from unitree_sdk2py.core.channel import ChannelSubscriber

    sub = ChannelSubscriber(topic, msg_type)
    sub.Init(on_message, SUBSCRIBER_QUEUE_LEN)
    return sub


def subscribe_state(on_message: Callable[[Any], None]) -> Any:
    """subscribe() to rt/sportmodestate."""
    from unitree_sdk2py.idl.unitree_go.msg.dds_ import SportModeState_

    return subscribe(SPORT_STATE_TOPIC, SportModeState_, on_message)
