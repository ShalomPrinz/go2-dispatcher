"""Placeholders for the values the generator writes into the catalog's copy of this module, from the config file,
contract and the skill.toml files (skills/openclaw/docs/openclaw.md). The generator never copies this file."""

from __future__ import annotations

NETWORK_INTERFACE: str = ""
YOLO_WEIGHTS: str = ""  # absolute path
YAW_SIGN: dict[str, int] = {}
COCO_CLASSES: tuple[str, ...] = ()
MOVE_LIMITS: dict[str, dict[str, float]] = {}  # skill -> {param: skill.toml max}
