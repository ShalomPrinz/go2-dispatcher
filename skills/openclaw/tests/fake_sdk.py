"""A fake SDK and detector stack for the catalog's direct runtime, installed by a sitecustomize in the skill process
(skills/openclaw/docs/openclaw.md#tests). Each client call is a JSON line in $FAKE_SDK_LOG; FAKE_SDK_AVOIDANCE=stuck
keeps obstacle avoidance off, FAKE_SDK_POSE=missing leaves position and imu_rpy out of the state messages,
FAKE_SDK_SIGTERM_AFTER sends SIGTERM in that command period, and FAKE_SDK_MODULES names a file that gets the loaded
project modules' files at exit. time.sleep returns at once, after moving the robot at the last Move's velocity for that
time and publishing its pose."""

from __future__ import annotations

import json
import math
import os
import signal
import sys
import threading
import time
import types
from typing import Any

_real_sleep, _real_exit = time.sleep, os._exit
STATE_PERIOD_S = 0.01
FRAME_SHAPE = (1080, 1920, 3)
PERSON_BOX = [860.0, 400.0, 1060.0, 800.0]  # x1, y1, x2, y2 on the camera axis
PERSON_CONF = 0.9
REPLY_TIMEOUT = 3104  # the SDK's code for a call with no reply


def _record(*call: Any) -> int:
    with open(os.environ["FAKE_SDK_LOG"], "a") as f:
        f.write(json.dumps(call) + "\n")
    return 0


class _Robot:
    """The pose the state messages report: time.sleep integrates the last Move's velocity until StopMove."""

    def __init__(self) -> None:
        self.velocity = (0.0, 0.0, 0.0)
        self.x = self.y = self.yaw = 0.0
        self.periods = 0  # sleeps with a velocity set
        self.handlers: list[Any] = []

    def message(self) -> SportModeState_:
        msg = SportModeState_()
        if os.environ.get("FAKE_SDK_POSE") != "missing":
            msg.position = (self.x, self.y, msg.body_height)
            msg.imu_state = types.SimpleNamespace(rpy=(0.0, 0.0, math.remainder(self.yaw, math.tau)))
        return msg

    def sleep(self, seconds: float) -> None:
        vx, vy, vyaw = self.velocity
        self.x += vx * seconds  # a walk keeps the heading at 0, so the body frame is the world frame
        self.y += vy * seconds
        self.yaw += vyaw * seconds
        self.periods += any(self.velocity)
        if str(self.periods) == os.environ.get("FAKE_SDK_SIGTERM_AFTER"):
            os.kill(os.getpid(), signal.SIGTERM)
        for handler in self.handlers:
            handler(self.message())


_robot = _Robot()


class _Client:
    def SetTimeout(self, seconds: float) -> None:
        pass

    def Init(self) -> None:
        pass


class SportClient(_Client):
    def StopMove(self) -> int:
        _robot.velocity = (0.0, 0.0, 0.0)
        return _record("StopMove")

    def StandDown(self) -> int:
        return _record("StandDown")

    def StandUp(self) -> int:
        return _record("StandUp")

    def BalanceStand(self) -> int:
        return _record("BalanceStand")

    def Stretch(self) -> int:
        return _record("Stretch")


class ObstaclesAvoidClient(_Client):
    def SwitchGet(self) -> tuple[int, bool | None]:
        _record("SwitchGet")
        # FAKE_SDK_SIGTERM_IN=SwitchGet: SIGTERM in the first call, swallowed as in the real SDK's reply wait
        if os.environ.pop("FAKE_SDK_SIGTERM_IN", None) == "SwitchGet":
            try:
                signal.raise_signal(signal.SIGTERM)
            except:  # noqa: E722
                return REPLY_TIMEOUT, None
        return 0, os.environ.get("FAKE_SDK_AVOIDANCE") != "stuck"

    def SwitchSet(self, on: bool) -> int:
        return _record("SwitchSet", on)

    def UseRemoteCommandFromApi(self, on: bool) -> int:
        return _record("UseRemoteCommandFromApi", on)

    def Move(self, vx: float, vy: float, vyaw: float) -> int:
        _robot.velocity = (vx, vy, vyaw)
        return _record("Move", vx, vy, vyaw)


class VideoClient(_Client):
    def GetImageSample(self) -> tuple[int, bytes]:
        return 0, b"jpeg"


class SportModeState_:
    body_height = 0.3
    mode = 0
    gait_type = 0
    position: Any = None
    velocity = (0.0, 0.0, 0.0)
    yaw_speed = 0.0
    error_code = 0
    imu_state: Any = None


class ChannelSubscriber:
    def __init__(self, topic: str, msg_type: type) -> None:
        pass

    def Init(self, handler: Any, queue_len: int) -> None:
        _robot.handlers.append(handler)

        def publish() -> None:
            while True:
                handler(_robot.message())
                _real_sleep(STATE_PERIOD_S)

        threading.Thread(target=publish, daemon=True).start()
        # FAKE_SDK_SIGTERM_IN=state: SIGTERM during the state_before read, which opens the subscription
        if os.environ.get("FAKE_SDK_SIGTERM_IN") == "state":
            signal.raise_signal(signal.SIGTERM)


class _Image:
    shape = FRAME_SHAPE


class _Row(list):
    def tolist(self) -> list:
        return list(self)


class YOLO:
    def __init__(self, weights: str) -> None:
        pass

    def predict(self, image: Any, **kwargs: Any) -> list:
        box = types.SimpleNamespace(cls=[0], conf=[PERSON_CONF], xyxy=[_Row(PERSON_BOX)])
        return [types.SimpleNamespace(names={0: "person"}, boxes=[box])]


def _module(name: str, **attrs: Any) -> None:
    for i in range(1, name.count(".") + 1):  # the parent packages
        sys.modules.setdefault(name.rsplit(".", i)[0], types.ModuleType(name.rsplit(".", i)[0]))
    module = types.ModuleType(name)
    module.__dict__.update(attrs)
    sys.modules[name] = module


def _exit(code: int) -> None:
    if path := os.environ.get("FAKE_SDK_MODULES"):
        files = {n: m.__file__ for n, m in sys.modules.items() if n.split(".")[0] in ("skills", "services")}
        with open(path, "w") as f:
            json.dump(files, f)
    _real_exit(code)


def install() -> None:
    os._exit = _exit  # type: ignore[assignment]  # run_skill's last call
    _module(
        "unitree_sdk2py.core.channel", ChannelFactoryInitialize=lambda d, i: None, ChannelSubscriber=ChannelSubscriber
    )
    _module("unitree_sdk2py.idl.unitree_go.msg.dds_", SportModeState_=SportModeState_)
    _module("unitree_sdk2py.go2.sport.sport_client", SportClient=SportClient)
    _module("unitree_sdk2py.go2.obstacles_avoid.obstacles_avoid_client", ObstaclesAvoidClient=ObstaclesAvoidClient)
    _module("unitree_sdk2py.go2.video.video_client", VideoClient=VideoClient)
    _module("ultralytics", YOLO=YOLO)
    _module("cv2", IMREAD_COLOR=1, imdecode=lambda buf, flag: _Image())
    _module("numpy", uint8="uint8", frombuffer=lambda data, dtype: data)
    time.sleep = _robot.sleep
