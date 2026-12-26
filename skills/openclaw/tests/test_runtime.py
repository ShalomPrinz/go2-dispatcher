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


def _run(site: tuple[Path, Path], log: Path, skill: str, params: dict, **fake: str) -> tuple[dict, list]:
    """The skill's response and the SDK calls it made; ``fake`` sets the fake SDK's environment variables."""
    root, sitedir = site
    env = {**os.environ, "PYTHONPATH": str(sitedir), "FAKE_SDK_LOG": str(log), **fake}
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
def test_walk_and_turn_stop_on_the_measured_target_with_avoidance_on(site: tuple[Path, Path], tmp_path: Path) -> None:
    """0.06 m per period: the fifth passes 0.3 m less the stop margin; 0.2 rad per period: the eighth passes 90."""
    response, calls = _run(site, tmp_path / "log", "walk", {"direction": "left", "distance_m": 0.3})
    assert response["status"] == "ok" and response["error"] is None
    assert response["observations"] == {
        "direction": "left",
        "distance_m": 0.3,
        "closed_loop": True,
        "walked_m": 0.3,
        "duration_s": 0.5,
        "sdk_ret": 0,
    }
    assert calls == AVOID_ON + [["Move", 0.0, VELOCITY_MPS, 0.0]] * 5 + AVOID_OFF
    assert response["state_before"]["posture"] == "standing" and response["state_after"]["backend"] == "real"

    response, calls = _run(site, tmp_path / "log", "turn", {"direction": "right", "angle_deg": 90})
    assert response["status"] == "ok"
    assert response["observations"]["closed_loop"] is True and response["observations"]["turned_deg"] == 91.7
    assert calls == AVOID_ON + [["Move", 0.0, 0.0, YAW_SIGN["right"] * YAW_RATE_RPS]] * 8 + AVOID_OFF


@pytest.mark.integration
def test_walk_without_a_position_runs_its_time_plus_the_lead(site: tuple[Path, Path], tmp_path: Path) -> None:
    """0.3 m / 0.6 m/s + 1.1 s = 1.6 s, under the cap."""
    params = {"direction": "forward", "distance_m": 0.3}
    response, calls = _run(site, tmp_path / "log", "walk", params, FAKE_SDK_POSE="missing")
    obs = response["observations"]
    assert response["status"] == "ok"
    assert (obs["closed_loop"], obs["walked_m"], obs["duration_s"]) == (False, None, 1.6)
    assert calls == AVOID_ON + [["Move", VELOCITY_MPS, 0.0, 0.0]] * 16 + AVOID_OFF


@pytest.mark.integration
def test_sigterm_mid_walk_still_stops_and_hands_the_remote_back(site: tuple[Path, Path], tmp_path: Path) -> None:
    params = {"direction": "forward", "distance_m": 3.0}
    response, calls = _run(site, tmp_path / "log", "walk", params, FAKE_SDK_SIGTERM_AFTER="4")
    assert response["error"]["code"] == "exception"
    assert calls == AVOID_ON + [["Move", VELOCITY_MPS, 0.0, 0.0]] * 4 + AVOID_OFF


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
    for distance_m in (3.5, -1.0):
        response, calls = _run(site, tmp_path / "log", "walk", {"direction": "forward", "distance_m": distance_m})
        assert response["error"]["code"] == "motion_rejected" and calls == []

    params = {"direction": "left", "angle_deg": 90}
    response, calls = _run(site, tmp_path / "log", "turn", params, FAKE_SDK_AVOIDANCE="stuck")
    assert response["error"]["code"] == "motion_rejected"
    assert calls == [["SwitchGet"], ["SwitchSet", True], ["SwitchGet"], ["UseRemoteCommandFromApi", False]]

    response, calls = _run(site, tmp_path / "log", "turn", {"direction": "left"})
    assert response["error"]["code"] == "exception" and calls == []
