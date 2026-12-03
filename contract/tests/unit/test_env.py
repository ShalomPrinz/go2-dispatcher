"""The skill process environment (contract/docs/contract.md)."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

from contract import env


def _child_env(tmp_path, base, fault=None, lease_token=None):
    return env.child_env(
        base,
        backend="stub",
        network_interface="eth0",
        yolo_weights="w.pt",
        stub_state_file="state.json",
        stub_time_scale=0.5,
        stub_objects={"cup": {"x": 1.0}},
        parent_pid=42,
        log_dir=tmp_path,
        fault=fault,
        lease_token=lease_token,
    )


def test_paths():
    assert env.vision_socket_path(7) == str(Path(tempfile.gettempdir()) / "go2-vision-7.sock")
    assert env.robot_socket_path("/logs") == "/logs/robot.sock"
    assert env.robot_lock_path("/logs/robot.sock") == "/logs/robot.lock"


def test_child_env_sets_contract_variables_and_keeps_base(tmp_path):
    result = _child_env(tmp_path, {"PATH": "/bin"})
    assert result["PATH"] == "/bin"
    assert result[env.BACKEND] == "stub"
    assert result[env.IFACE] == "eth0"
    assert result[env.STUB_TIME_SCALE] == "0.5"
    assert json.loads(result[env.STUB_OBJECTS]) == {"cup": {"x": 1.0}}
    assert result[env.PARENT_PID] == "42"
    assert result[env.VISION_SOCKET] == env.vision_socket_path(42)
    assert result[env.ROBOT_SOCKET] == env.robot_socket_path(tmp_path)
    assert env.STUB_FAULT not in result and env.LEASE_TOKEN not in result


def test_child_env_never_inherits_fault_or_lease_token(tmp_path):
    base = {env.STUB_FAULT: "old", env.LEASE_TOKEN: "old"}
    assert env.STUB_FAULT not in _child_env(tmp_path, base)
    result = _child_env(tmp_path, base, fault="new", lease_token="tok")
    assert result[env.STUB_FAULT] == "new"
    assert result[env.LEASE_TOKEN] == "tok"
