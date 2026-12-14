"""Placeholders for the values the generator writes into the catalog's copy of this module, from the config file,
contract, the robot and vision sources and the skill.toml files (skills/openclaw/docs/openclaw.md). The generator
never copies this file."""

from __future__ import annotations

NETWORK_INTERFACE: str = ""
YOLO_WEIGHTS: str = ""  # absolute path
YAW_SIGN: dict[str, int] = {}
COCO_CLASSES: tuple[str, ...] = ()
MOVE_LIMITS: dict[str, dict[str, float]] = {}  # skill -> {param: skill.toml max}
CMD_PERIOD_S: float = 0.1
SPORT_CLIENT_TIMEOUT_S: float = 5.0
STATE_WAIT_S: float = 1.0
SPORT_STATE_TOPIC: str = ""
AVOID_SWITCH_WAIT_S: float = 5.0
POSTURE_SITTING_MAX_M: float = 0.0
POSTURE_STANDING_MIN_M: float = 0.0
CAMERA_TIMEOUT_S: float = 0.5
GRAB_ATTEMPTS: int = 2
IMGSZ: int = 640
CONF: float = 0.4
