"""Real Unitree Go2 backend (services/robot/docs/robot.md): this system's part around the SDK calls in services/sdk.

SDK imports are inside functions, so importing this module needs only the standard library. DDS init is
services/backend/dds.py, shared with the detector in services/vision/detectors/real.py, used only by the vision
service.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import Any

from contract.schema import ObstacleDistances, RobotState
from services.backend import dds
from services.robot.backends import ArmHook, NoArmHook, SportClient, StartupFailed, Wait
from services.robot.protocol import StateUnavailable
from services.robot.state_store import StateStore
from services.sdk import channel, clients, state
from services.sdk.constants import STATE_WAIT_S

RANGE_INFO_TOPIC = "rt/utlidar/range_info"
RANGE_INFO_STALE_S = 0.5  # older than this -> no distances (tunable, services/robot/docs/robot.md)
RANGE_INFO_MAX_M = 5.0  # larger values are taken as "nothing seen" (tunable, services/robot/docs/robot.md)

# --- clients ----------------------------------------------------------------------


def get_sport_client() -> SportClient:
    """One SportClient: the robot service's for its lifetime, or the stop_move utility's own."""
    dds.init_dds()
    return clients.sport_client()


class AvoidingClient:
    """The service's sport client: walk and turn velocities go through the avoid client, everything else (the
    actions and StopMove) through the SportClient."""

    def __init__(self, sport: SportClient, avoid: Any) -> None:
        self._sport = sport
        self._avoid = avoid

    def Move(self, vx: float, vy: float, vyaw: float) -> int:
        return self._avoid.Move(vx, vy, vyaw)

    def StopMove(self) -> int:
        return self._sport.StopMove()

    def StandDown(self) -> int:
        return self._sport.StandDown()

    def Stretch(self) -> int:
        return self._sport.Stretch()

    def StandUp(self) -> int:
        return self._sport.StandUp()

    def BalanceStand(self) -> int:
        return self._sport.BalanceStand()


# --- state ------------------------------------------------------------------------


def subscribe_state(on_message: Callable[[Any], None]) -> Any:
    """Init DDS and subscribe ``on_message`` to rt/sportmodestate; keep the returned subscriber alive."""
    dds.init_dds()
    return channel.subscribe_state(on_message)


def subscribe_range_info(on_message: Callable[[Any], None]) -> Any:
    """Subscribe ``on_message`` to rt/utlidar/range_info (DDS already initialised); keep the subscriber alive."""
    from unitree_sdk2py.idl.geometry_msgs.msg.dds_ import PointStamped_

    return channel.subscribe(RANGE_INFO_TOPIC, PointStamped_, on_message)


class RangeInfoSource:
    """The latest rt/utlidar/range_info point and its receive time; put() is the subscriber callback."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._latest: tuple[float, list[float | None]] | None = None

    def put(self, msg: Any) -> None:
        point = getattr(msg, "point", None)
        raw = [state.to_float(getattr(point, axis, None)) for axis in "xyz"]
        with self._lock:
            self._latest = (self._clock(), raw)

    def fresh(self) -> list[float | None] | None:
        """The latest point, or None if none came yet or it is older than RANGE_INFO_STALE_S."""
        with self._lock:
            latest = self._latest
        if latest is None or self._clock() - latest[0] > RANGE_INFO_STALE_S:
            return None
        return latest[1]


def derive_obstacles(raw: list[float | None] | None) -> ObstacleDistances | None:
    """`range_info` [front, left, right] -> per-direction metres; <= 0, above RANGE_INFO_MAX_M or None -> None."""
    if raw is None:
        return None
    front, left, right = (d if d is not None and 0 < d <= RANGE_INFO_MAX_M else None for d in raw)
    return ObstacleDistances(front=front, left=left, right=right)


def state_from_msg(msg: Any, range_info: RangeInfoSource | None = None) -> RobotState:
    range_info_raw = None if range_info is None else range_info.fresh()
    return RobotState(**state.fields(msg), obstacle_m=derive_obstacles(range_info_raw), range_info_raw=range_info_raw)


# --- the backend -------------------------------------------------------------------


def _wait(seconds: float, abort: threading.Event) -> None:
    abort.wait(seconds)


class RealBackend:
    """The real Go2 (services/robot/docs/robot.md#real-backend): DDS, SportClient and rt/sportmodestate."""

    name = "real"

    def __init__(self) -> None:
        self._store = StateStore(state_from_msg)  # this process's own subscription: the utilities only
        self._subscriber: Any = None
        self._avoid: Any = None  # the service's avoid client, once motion() took the remote's commands

    def init_dds(self) -> None:
        dds.init_dds()

    def setup_timing(self) -> dict[str, float]:
        ms = dds.dds_init_ms()
        return {} if ms is None else {"dds_init_ms": ms}

    def sport_client(self) -> SportClient:
        return get_sport_client()

    def sample_state(self) -> RobotState:
        """The utilities' own DDS read: wait up to STATE_WAIT_S for a message that arrived after this call; else
        use the latest earlier one; else raise StateUnavailable. Skills read state through the robot service."""
        min_seq = self._store.seq + 1
        if self._subscriber is None:
            self._subscriber = subscribe_state(self._store.put)
        reading = self._store.read(min_seq, STATE_WAIT_S)
        if reading is None:
            raise StateUnavailable(f"no {channel.SPORT_STATE_TOPIC} message within {STATE_WAIT_S:g}s")
        return reading.state

    def start_source(self) -> tuple[StateStore, object]:
        """The service's store and its subscribers, rt/sportmodestate and rt/utlidar/range_info (DDS init happens
        here)."""
        range_info = RangeInfoSource()
        store = StateStore(lambda msg: state_from_msg(msg, range_info))
        return store, (subscribe_state(store.put), subscribe_range_info(range_info.put))

    def motion(self, store: StateStore) -> tuple[SportClient, Wait, ArmHook]:
        """The service's clients, after the state subscription's DDS init: avoidance is confirmed on first, else
        StartupFailed; velocities go through the avoid client. The motion clock is real time and an arm does
        nothing here."""
        sport = get_sport_client()
        avoid = clients.avoid_client()
        refused = clients.require_avoidance(avoid)
        if refused is not None:
            raise StartupFailed(refused)
        self._avoid = avoid
        return AvoidingClient(sport, avoid), _wait, NoArmHook()

    def restore_remote_command(self) -> None:
        """UseRemoteCommandFromApi(False) on the service's avoid client, or on a fresh one (the fallback stop)."""
        avoid = self._avoid
        if avoid is None:
            dds.init_dds()
            avoid = clients.avoid_client()
        ret = avoid.UseRemoteCommandFromApi(False)
        if ret != 0:
            raise RuntimeError(f"UseRemoteCommandFromApi(False) returned {ret}")

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)
