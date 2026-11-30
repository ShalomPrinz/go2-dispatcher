"""Real Unitree Go2 backend (services/robot/docs/robot.md).

All third-party imports (unitree_sdk2py) are inside functions, so importing this module
needs only the standard library. DDS init is services/backend/dds.py, shared with the detector in
services/vision/detectors/real.py, used only by the vision service.
"""

from __future__ import annotations

import math
import threading
import time
from collections.abc import Callable
from typing import Any

from contract.schema import ObstacleDistances, Posture, RobotState
from services.backend import dds
from services.robot.backends import ArmHook, NoArmHook, SportClient, StartupFailed, Wait
from services.robot.protocol import SPORT_CLIENT_TIMEOUT_S, StateUnavailable
from services.robot.state_store import STATE_WAIT_S, StateStore

SPORT_STATE_TOPIC = "rt/sportmodestate"
SUBSCRIBER_QUEUE_LEN = 10
POSTURE_SITTING_MAX_M = 0.15  # (tunable, services/robot/docs/robot.md)
POSTURE_STANDING_MIN_M = 0.22  # (tunable, services/robot/docs/robot.md)
AVOID_SWITCH_WAIT_S = (
    5.0  # Move is ignored for a while after a switch; unverified (tunable, services/robot/docs/robot.md)
)
RANGE_INFO_TOPIC = "rt/utlidar/range_info"
RANGE_INFO_STALE_S = 0.5  # older than this -> no distances (tunable, services/robot/docs/robot.md)
RANGE_INFO_MAX_M = 5.0  # larger values are taken as "nothing seen" (tunable, services/robot/docs/robot.md)

# --- sport client -------------------------------------------------------------


def get_sport_client() -> SportClient:
    """One SportClient: the robot service's for its lifetime, or the stop_move utility's own."""
    dds.init_dds()
    from unitree_sdk2py.go2.sport.sport_client import SportClient

    client = SportClient()
    client.SetTimeout(SPORT_CLIENT_TIMEOUT_S)
    client.Init()
    return client


# --- obstacle avoidance --------------------------------------------------------------


def get_avoid_client() -> Any:
    """One ObstaclesAvoidClient (DDS already initialised)."""
    from unitree_sdk2py.go2.obstacles_avoid.obstacles_avoid_client import ObstaclesAvoidClient

    client = ObstaclesAvoidClient()
    client.SetTimeout(SPORT_CLIENT_TIMEOUT_S)
    client.Init()
    return client


def avoidance_on(avoid: Any) -> bool:
    code, enabled = avoid.SwitchGet()
    return code == 0 and enabled is True


def require_avoidance(avoid: Any, sleep: Callable[[float], None] | None = None) -> None:
    """Confirm avoidance is on (switching it on and waiting if it is off), then hand the remote's commands to
    the API; raises StartupFailed (services/robot/docs/robot.md#obstacle-avoidance)."""
    sleep = sleep or time.sleep  # resolved at call time, so a test can patch it
    if not avoidance_on(avoid):
        ret = avoid.SwitchSet(True)
        if ret != 0:
            raise StartupFailed(f"obstacle avoidance is off and SwitchSet(True) returned {ret}")
        sleep(AVOID_SWITCH_WAIT_S)
        if not avoidance_on(avoid):
            raise StartupFailed("obstacle avoidance is not confirmed on after SwitchSet(True)")
    ret = avoid.UseRemoteCommandFromApi(True)
    if ret != 0:
        raise StartupFailed(f"UseRemoteCommandFromApi(True) returned {ret}")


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
    from unitree_sdk2py.core.channel import ChannelSubscriber
    from unitree_sdk2py.idl.unitree_go.msg.dds_ import SportModeState_

    sub = ChannelSubscriber(SPORT_STATE_TOPIC, SportModeState_)
    sub.Init(on_message, SUBSCRIBER_QUEUE_LEN)
    return sub


def subscribe_range_info(on_message: Callable[[Any], None]) -> Any:
    """Subscribe ``on_message`` to rt/utlidar/range_info (DDS already initialised); keep the subscriber alive."""
    from unitree_sdk2py.core.channel import ChannelSubscriber
    from unitree_sdk2py.idl.geometry_msgs.msg.dds_ import PointStamped_

    sub = ChannelSubscriber(RANGE_INFO_TOPIC, PointStamped_)
    sub.Init(on_message, SUBSCRIBER_QUEUE_LEN)
    return sub


def _plain(v):
    """numpy / ctypes scalar -> plain Python number."""
    if hasattr(v, "item"):
        v = v.item()
    if hasattr(v, "value") and not isinstance(v, (int, float)):
        v = v.value
    return v


def _float(v) -> float | None:
    try:
        f = float(_plain(v))
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _int(v) -> int | None:
    v = _plain(v)
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, float):
        return int(v) if math.isfinite(v) else None
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _floats(v, n: int) -> list[float] | None:
    """A list of n finite floats, else None (one bad element nulls the whole list)."""
    if v is None:
        return None
    try:
        items = [_float(x) for x in list(v)[:n]]
    except TypeError:
        return None
    floats = [x for x in items if x is not None]
    return floats if len(floats) == n else None


class RangeInfoSource:
    """The latest rt/utlidar/range_info point and its receive time; put() is the subscriber callback."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._latest: tuple[float, list[float | None]] | None = None

    def put(self, msg: Any) -> None:
        point = getattr(msg, "point", None)
        raw = [_float(getattr(point, axis, None)) for axis in "xyz"]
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


def derive_posture(body_height: float | None, mode: int | None) -> Posture:
    """The single posture rule (services/robot/docs/robot.md): body_height < SITTING_MAX -> "sitting";
    >= STANDING_MIN -> "standing"; otherwise or None -> "unknown". `mode` is unused in v1."""
    del mode  # unused in v1 (services/robot/docs/robot.md)
    if body_height is None:
        return "unknown"
    if body_height < POSTURE_SITTING_MAX_M:
        return "sitting"
    if body_height >= POSTURE_STANDING_MIN_M:
        return "standing"
    return "unknown"


def state_from_msg(msg, range_info: RangeInfoSource | None = None) -> RobotState:
    imu = getattr(msg, "imu_state", None)
    body_height = _float(getattr(msg, "body_height", None))
    mode = _int(getattr(msg, "mode", None))
    range_info_raw = None if range_info is None else range_info.fresh()
    return RobotState(
        t=time.time(),
        backend="real",
        posture=derive_posture(body_height, mode),
        mode=mode,
        gait_type=_int(getattr(msg, "gait_type", None)),
        body_height=body_height,
        position=_floats(getattr(msg, "position", None), 3),
        velocity=_floats(getattr(msg, "velocity", None), 3),
        yaw_speed=_float(getattr(msg, "yaw_speed", None)),
        imu_rpy=_floats(getattr(imu, "rpy", None), 3),
        error_code=_int(getattr(msg, "error_code", None)),
        obstacle_m=derive_obstacles(range_info_raw),
        range_info_raw=range_info_raw,
    )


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
            raise StateUnavailable(f"no {SPORT_STATE_TOPIC} message within {STATE_WAIT_S:g}s")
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
        avoid = get_avoid_client()
        require_avoidance(avoid)
        self._avoid = avoid
        return AvoidingClient(sport, avoid), _wait, NoArmHook()

    def restore_remote_command(self) -> None:
        """UseRemoteCommandFromApi(False) on the service's avoid client, or on a fresh one (the fallback stop)."""
        avoid = self._avoid
        if avoid is None:
            dds.init_dds()
            avoid = get_avoid_client()
        ret = avoid.UseRemoteCommandFromApi(False)
        if ret != 0:
            raise RuntimeError(f"UseRemoteCommandFromApi(False) returned {ret}")

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)
