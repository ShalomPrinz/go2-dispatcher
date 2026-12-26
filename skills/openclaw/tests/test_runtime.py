"""The catalog's direct runtime: each generated skill runs once against a fake SDK (fake_sdk.py), including the
two safety guards (skills/openclaw/docs/openclaw.md)."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

from contract.constants import YAW_SIGN
from skills.openclaw.generate import LAUNCHER, SDK_DIR, generate
from skills.openclaw.texts import OPEN_LOOP_SECTIONS
from skills.turn.skill import YAW_RATE_RPS
from skills.walk.skill import VELOCITY_MPS

TESTS_DIR = Path(__file__).resolve().parent
AVOID_ON = [["SwitchGet"], ["UseRemoteCommandFromApi", True]]
AVOID_OFF = [["StopMove"], ["UseRemoteCommandFromApi", False]]


@pytest.fixture(scope="module")
def site(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path]:
    """The catalog's root folder and a sitecustomize folder that installs the fake SDK."""
    root = tmp_path_factory.mktemp("openclaw-runtime")
    (root / "models").mkdir()
    (root / "models" / "w.pt").write_bytes(b"")
    config = root / "config.toml"
    config.write_text('[robot]\nnetwork_interface = "eth9"\nyolo_weights = "models/w.pt"\n')
    catalog = generate(config, root / "out")
    sitedir = root / "site"
    sitedir.mkdir()
    (sitedir / "sitecustomize.py").write_text(
        f"import sys\nsys.path.insert(0, {str(TESTS_DIR)!r})\nimport fake_sdk\nfake_sdk.install()\n"
    )
    return catalog.parent, sitedir


def _run(site: tuple[Path, Path], log: Path, skill: str, params: dict, avoidance: str = "on") -> tuple[dict, list]:
    """The skill's response and the SDK calls it made."""
    root, sitedir = site
    env = {**os.environ, "PYTHONPATH": str(sitedir), "FAKE_SDK_LOG": str(log), "FAKE_SDK_AVOIDANCE": avoidance}
    proc = subprocess.run(
        [str(root / LAUNCHER), skill, json.dumps(params)],
        cwd=sitedir,  # no cd into the catalog: the launcher puts it first on sys.path
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert len(proc.stdout.splitlines()) == 1, proc.stderr
    response = json.loads(proc.stdout)
    assert proc.returncode == (0 if response["status"] == "ok" else 1), proc.stderr
    calls = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
    log.unlink(missing_ok=True)
    return response, calls


@pytest.mark.integration
def test_walk_and_turn_move_open_loop_with_avoidance_on_then_stop(site: tuple[Path, Path], tmp_path: Path) -> None:
    response, calls = _run(site, tmp_path / "log", "walk", {"direction": "forward", "distance_m": 0.3})
    assert response["status"] == "ok" and response["error"] is None
    assert response["observations"] == {
        "direction": "forward",
        "distance_m": 0.3,
        "closed_loop": False,
        "walked_m": None,
        "duration_s": 0.5,
        "sdk_ret": 0,
    }
    assert calls == AVOID_ON + [["Move", VELOCITY_MPS, 0.0, 0.0]] * 5 + AVOID_OFF
    assert response["state_before"]["posture"] == "standing" and response["state_after"]["backend"] == "real"

    response, calls = _run(site, tmp_path / "log", "turn", {"direction": "left", "angle_deg": 9})
    assert response["status"] == "ok"
    assert response["observations"]["closed_loop"] is False and response["observations"]["turned_deg"] is None
    assert calls == AVOID_ON + [["Move", 0.0, 0.0, YAW_SIGN["left"] * YAW_RATE_RPS]] + AVOID_OFF


@pytest.mark.integration
def test_sit_stand_stretch_run_their_actions(site: tuple[Path, Path], tmp_path: Path) -> None:
    for skill, expected in (("sit", ["StandDown"]), ("stand", ["StandUp", "BalanceStand"]), ("stretch", ["Stretch"])):
        response, calls = _run(site, tmp_path / "log", skill, {})
        assert response["status"] == "ok" and response["observations"] == {"sdk_ret": 0}, skill
        assert calls == [[call] for call in expected], skill


@pytest.mark.integration
def test_wait_is_a_plain_sleep_with_no_sdk_call(site: tuple[Path, Path], tmp_path: Path) -> None:
    response, calls = _run(site, tmp_path / "log", "wait", {"seconds": 0.2})
    assert response["status"] == "ok" and response["observations"] == {"waited_s": 0.2}
    assert calls == []


@pytest.mark.integration
def test_sigterm_before_the_motion_never_moves(
    site: tuple[Path, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """During the state_before read, and swallowed by the SDK inside the avoidance guard."""
    walk = {"direction": "forward", "distance_m": 0.3}
    monkeypatch.setenv("FAKE_SDK_SIGTERM_IN", "state")
    for skill, params in (("walk", walk), ("stand", {})):
        response, calls = _run(site, tmp_path / "log", skill, params)
        assert calls == [], skill
        assert response["status"] == "error" and response["error"]["code"] == "exception", skill

    monkeypatch.setenv("FAKE_SDK_SIGTERM_IN", "SwitchGet")
    response, calls = _run(site, tmp_path / "log", "walk", walk)
    assert "Move" not in [call[0] for call in calls]
    assert calls[-1] == ["UseRemoteCommandFromApi", False]
    assert response["status"] == "error" and response["error"]["code"] == "exception"


@pytest.mark.integration
def test_detect_object_reads_one_frame_in_the_process(site: tuple[Path, Path], tmp_path: Path) -> None:
    response, _ = _run(site, tmp_path / "log", "detect_object", {"target": "person"})
    assert response["status"] == "ok", response["error"]
    obs = response["observations"]
    assert obs["object_found"] is True and obs["angle_deg"] == 0.0 and obs["confidence"] == 0.9
    assert isinstance(obs["distance_m"], float) and {"load_ms", "exec_ms"} <= response["timing"].keys()


@pytest.mark.integration
def test_every_project_module_comes_from_the_catalog(site: tuple[Path, Path], tmp_path: Path) -> None:
    """Launched through a symlink from the repository, where this system's skills and services are importable too."""
    root, sitedir = site
    link, modules = tmp_path / LAUNCHER, tmp_path / "modules"
    link.symlink_to(root / LAUNCHER)
    env = {**os.environ, "PYTHONPATH": str(sitedir), "FAKE_SDK_LOG": str(tmp_path / "log")}
    subprocess.run(
        [str(link), "detect_object", '{"target": "person"}'],
        cwd=SDK_DIR.parents[1],
        env={**env, "FAKE_SDK_MODULES": str(modules)},
        capture_output=True,
        check=True,
        timeout=20,
    )
    loaded = json.loads(modules.read_text())
    assert {"skills.runtime", "services", "services.sdk.yolo", "services.sdk.boxes"} <= loaded.keys()
    assert all(Path(file).is_relative_to(root) for file in loaded.values()), loaded


@pytest.mark.integration
def test_guards_and_a_missing_param_fail_without_moving(site: tuple[Path, Path], tmp_path: Path) -> None:
    response, calls = _run(site, tmp_path / "log", "walk", {"direction": "forward", "distance_m": 3.5})
    assert response["error"]["code"] == "motion_rejected" and calls == []

    response, calls = _run(site, tmp_path / "log", "turn", {"direction": "left", "angle_deg": 90}, avoidance="stuck")
    assert response["error"]["code"] == "motion_rejected"
    assert calls == [["SwitchGet"], ["SwitchSet", True], ["SwitchGet"], ["UseRemoteCommandFromApi", False]]

    response, calls = _run(site, tmp_path / "log", "turn", {"direction": "left"})
    assert response["error"]["code"] == "exception" and calls == []


def test_open_loop_texts_name_the_skills_speeds() -> None:
    assert f"{VELOCITY_MPS} m/s" in OPEN_LOOP_SECTIONS["walk"]["Effect"]
    assert f"{YAW_RATE_RPS} rad/s" in OPEN_LOOP_SECTIONS["turn"]["Effect"]
