"""The skill process environment contract (contract/docs/contract.md): every ``GO2_*`` variable the
executor sets, and the builder that sets them. Standard library only."""

from __future__ import annotations

import json
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path

BACKEND = "GO2_BACKEND"
IFACE = "GO2_IFACE"
YOLO_WEIGHTS = "GO2_YOLO_WEIGHTS"
STUB_STATE_FILE = "GO2_STUB_STATE_FILE"
STUB_TIME_SCALE = "GO2_STUB_TIME_SCALE"
STUB_OBJECTS = "GO2_STUB_OBJECTS"
STUB_FAULT = "GO2_STUB_FAULT"
PARENT_PID = "GO2_PARENT_PID"
VISION_SOCKET = "GO2_VISION_SOCKET"
ROBOT_SOCKET = "GO2_ROBOT_SOCKET"
LEASE_TOKEN = "GO2_LEASE_TOKEN"
WAKE_ON = "GO2_WAKE_ON"


def vision_socket_path(parent_pid: int) -> str:
    """The vision service's Unix socket for one dispatcher: ``<tempdir>/go2-vision-<parent_pid>.sock``."""
    return str(Path(tempfile.gettempdir()) / f"go2-vision-{parent_pid}.sock")


def robot_socket_path(log_dir: str | Path) -> str:
    """The robot service's Unix socket, one per log dir: ``<log_dir>/robot.sock``."""
    return str(Path(log_dir) / "robot.sock")


def robot_lock_path(socket_path: str | Path) -> str:
    """The lock file that guards the robot service's socket: the socket path with suffix ``.lock``."""
    return str(Path(socket_path).with_suffix(".lock"))


def child_env(
    base: Mapping[str, str],
    *,
    backend: str,
    network_interface: str,
    yolo_weights: str,
    stub_state_file: str,
    stub_time_scale: float,
    stub_objects: Mapping[str, Mapping[str, float]],
    parent_pid: int,
    log_dir: str | Path,
    fault: str | None = None,
    lease_token: str | None = None,
    wake_on: Sequence[tuple[str, float | None]] = (),
) -> dict[str, str]:
    """``base`` plus the contract variables; ``GO2_STUB_FAULT``, ``GO2_LEASE_TOKEN`` and ``GO2_WAKE_ON`` are set only
    from ``fault``, ``lease_token`` and ``wake_on`` (class, within_m pairs), never inherited."""
    env = {k: v for k, v in base.items() if k not in (STUB_FAULT, LEASE_TOKEN, WAKE_ON)}
    env.update(
        {
            "PYTHONUNBUFFERED": "1",
            BACKEND: backend,
            IFACE: network_interface,
            YOLO_WEIGHTS: yolo_weights,
            STUB_STATE_FILE: stub_state_file,
            STUB_TIME_SCALE: repr(stub_time_scale),
            STUB_OBJECTS: json.dumps({k: dict(v) for k, v in stub_objects.items()}),
            PARENT_PID: str(parent_pid),
            VISION_SOCKET: vision_socket_path(parent_pid),
            ROBOT_SOCKET: robot_socket_path(log_dir),
        }
    )
    if fault:
        env[STUB_FAULT] = fault
    if lease_token:
        env[LEASE_TOKEN] = lease_token
    if wake_on:
        env[WAKE_ON] = json.dumps([{"class": c, "within_m": w} for c, w in wake_on])
    return env
