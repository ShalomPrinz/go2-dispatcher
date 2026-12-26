"""The seven skills on the stub backend, with the robot service and an armed lease: contract, stub behaviour,
faults, orphan watchdog (contract/docs/contract.md, skills/docs/skills.md, tests/docs/testing.md)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time

import pytest
from pydantic import TypeAdapter

from contract import faults
from contract.env import WAKE_ON
from contract.schema import SkillResponse
from services.backend import stub_state
from services.robot.backends import sim
from skills.runtime.faults import GARBAGE_TEXT
from tests.helpers import REPO_ROOT
from tests.integration import robot, vision
from tests.integration.skill_process import run_module, single_response, stub_env

pytestmark = pytest.mark.integration

RESPONSE = TypeAdapter(SkillResponse)

VALID = {
    "walk": {"direction": "forward", "distance_m": 0.3},
    "turn": {"direction": "left", "angle_deg": 30},
    "sit": {},
    "stand": {},
    "stretch": {},
    "detect_object": {"target": "chair"},
    "wait": {"seconds": 1},
}
SKILLS = list(VALID)


def state_file(tmp_path):
    return tmp_path / "stub_state.json"


@pytest.fixture
def svc(tmp_path):
    with robot.running(stub_env(tmp_path)) as service:
        yield service


def run_ok(name, params, env):
    proc = run_module(name, params, env)
    resp = RESPONSE.validate_python(single_response(proc))
    assert proc.returncode == 0, proc.stderr
    assert resp.status == "ok", resp
    return resp


# --- contract -------------------------------------------------------------------


@pytest.mark.parametrize("name", SKILLS)
def test_contract_valid(svc, name):
    with vision.running(svc.env) as env:
        resp = run_ok(name, VALID[name], svc.arm(env))
    assert resp.skill == name and resp.error is None
    assert resp.state_before is not None and resp.state_before.backend == "stub"
    assert resp.state_after is not None and resp.state_after.backend == "stub"
    assert resp.state_error is None
    assert list(resp.timing)[0] == "robot_connect_ms"  # skills never touch DDS
    assert {"exec_ms", "state_ms", "total_ms"} <= set(resp.timing)
    assert not {"dds_init_ms", "client_init_ms"} & set(resp.timing)
    assert ("connect_ms" in resp.timing) == (name == "detect_object")  # the vision service connect


def test_invalid_json(tmp_path):
    """parse_params is tested in process (skills/tests/unit/test_skill_helpers.py); this proves the
    mapping to invalid_params and exit 1."""
    proc = run_module("walk", "not json", stub_env(tmp_path))
    resp = RESPONSE.validate_python(single_response(proc))
    assert proc.returncode == 1
    assert resp.status == "error" and resp.error is not None and resp.error.code == "invalid_params"


def test_backend_not_configured(tmp_path):
    env = stub_env(tmp_path)
    env.pop("GO2_BACKEND")
    proc = run_module("walk", VALID["walk"], env)
    resp = RESPONSE.validate_python(single_response(proc))
    assert proc.returncode == 1
    assert resp.error is not None
    assert resp.error.code == "backend_not_configured"
    assert "Traceback" not in proc.stderr


def test_fresh_interpreter_import_is_side_effect_free():
    """Every skills, robot, vision and contract module imports without heavy modules or output."""
    code = r"""
import contextlib, importlib, io, json, pkgutil, sys

def modules(package):
    # every module below the package, except its tests and the __main__ files that run a skill
    found = []
    for m in pkgutil.iter_modules(importlib.import_module(package).__path__):
        name = f"{package}.{m.name}"
        if m.name in ("tests", "__main__") or name == "skills.openclaw":  # the catalog generator, not a skill process
            continue
        found.append(name)
        if m.ispkg:
            found += modules(name)
    return found

# contract.manifest is the dispatcher-only skill manifest parser; no skill process loads it
packages = ("skills", "services.robot", "services.vision", "services.backend", "services.sdk", "contract")
names = sorted(n for p in packages for n in modules(p) if n != "contract.manifest")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    mods = {n: importlib.import_module(n) for n in names}
heavy = [m for m in ("unitree_sdk2py", "cv2", "ultralytics", "numpy", "cyclonedds")
         if m in sys.modules]
policies = {n.removeprefix("skills."): getattr(m, "POLICY", None) and m.POLICY.name
            for n, m in mods.items() if n.startswith("skills.")}
print(json.dumps({"modules": names, "heavy": heavy, "out": buf.getvalue(),
                  "policies": policies}))
"""
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=30,
        env={k: v for k, v in os.environ.items() if not k.startswith("GO2_")},
    )
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout.strip().splitlines()[-1])
    assert {
        "contract.backend",
        "contract.constants",
        "contract.env",
        "contract.faults",
        "contract.policy",
        "contract.process",
        "contract.runtime",
        "contract.schema",
        "contract.stub",
        "contract.vision",
        "contract.wire",
        # the client surfaces a skill process loads
        "services.robot.client",
        "services.robot.protocol",
        "services.robot.state_store",
        "services.sdk.constants",
        "services.sdk.result",
        "services.sdk.target",
        "services.vision.client",
        "services.vision.protocol",
        # the shared backend package, the dispatcher's stub control
        "services.backend.dds",
        "services.backend.stub_state",
        "services.robot.stub",
        # the shared SDK package, the services, backends, detectors and utilities import their heavy modules lazily
        "services.robot.backends",
        "services.robot.backends.faults",
        "services.robot.backends.real",
        "services.robot.backends.sim",
        "services.robot.lease",
        "services.robot.lock",
        "services.robot.read_state",
        "services.robot.service",
        "services.robot.service.fields",
        "services.robot.service.lease",
        "services.robot.service.motion",
        "services.robot.service.server",
        "services.robot.stop_move",
        "services.sdk.boxes",
        "services.sdk.camera",
        "services.sdk.channel",
        "services.sdk.clients",
        "services.sdk.move",
        "services.sdk.state",
        "services.sdk.yolo",
        "services.vision.detectors.real",
        "services.vision.detectors.stub",
        "services.vision.service",
        "skills.runtime",
        "skills.runtime.faults",
        "skills.runtime.motion",
        "skills.runtime.runner",
        "skills.runtime.vision",
        *(f"skills.{n}" for n in SKILLS),
        *(f"skills.{n}.settings" for n in SKILLS),
        *(f"skills.{n}.skill" for n in SKILLS),
    } <= set(out["modules"])
    assert out["heavy"] == [] and out["out"] == "" and proc.stderr == ""
    for n in SKILLS:
        assert out["policies"][n] == out["policies"][f"{n}.settings"] == n


# --- observations -----------------------------------------------------------------


def test_walk_observations(svc):
    resp = run_ok("walk", {"direction": "backward", "distance_m": 0.3}, svc.arm())
    # stopped by the measured position, not the cap: 11 dead-time commands, then 5 of 0.06 m pass 0.3 m minus the margin
    obs = {"direction": "backward", "distance_m": 0.3, "duration_s": 1.6, "sdk_ret": 0}
    assert resp.observations == {**obs, "closed_loop": True, "walked_m": 0.3}
    assert resp.state_after is not None and resp.state_after.position == pytest.approx([-0.3, 0.0, 0.32])


def test_stuck_walk_runs_to_its_cap(svc):
    resp = run_ok("walk", {"direction": "forward", "distance_m": 0.3}, svc.arm(fault="stuck"))
    assert (resp.observations["duration_s"], resp.observations["walked_m"]) == (2.4, 0.0)


def test_turn_observations(svc):
    resp = run_ok("turn", {"direction": "right", "angle_deg": 90}, svc.arm())
    # stopped by the measured yaw, not the cap: 2 dead-time commands, then 8 of 0.2 rad pass 90 deg minus the margin
    obs = {
        "direction": "right",
        "angle_deg": 90.0,
        "duration_s": 1.0,
        "sdk_ret": 0,
        "closed_loop": True,
        "turned_deg": 91.7,
    }
    assert resp.observations == obs


# --- stub behaviour -----------------------------------------------------------------


def test_sit_then_walk_fails(tmp_path, svc):
    resp = run_ok("sit", {}, svc.arm())
    assert resp.observations == {"sdk_ret": 0}
    assert stub_state.read_posture(state_file(tmp_path)) == "sitting"

    proc = run_module("walk", VALID["walk"], svc.arm())
    walk = RESPONSE.validate_python(single_response(proc))
    assert proc.returncode == 1
    assert walk.error is not None
    assert walk.status == "error" and walk.error.code == "sdk_error"
    assert walk.error.message == f"Move returned {sim.STUB_ERR_NOT_STANDING}"
    assert walk.observations["sdk_ret"] == sim.STUB_ERR_NOT_STANDING
    assert stub_state.read_posture(state_file(tmp_path)) == "sitting"


def test_sit_while_sitting_is_ok(tmp_path, svc):
    stub_state.write_posture("sitting", state_file(tmp_path))
    run_ok("sit", {}, svc.arm())


def test_stand_after_sit_lets_walk_run(tmp_path, svc):
    stub_state.write_posture("sitting", state_file(tmp_path))
    resp = run_ok("stand", {}, svc.arm())
    assert resp.observations == {"sdk_ret": 0}
    assert resp.state_after is not None and resp.state_after.posture == "standing"
    run_ok("walk", VALID["walk"], svc.arm())


def test_stand_while_standing_is_ok(svc):
    run_ok("stand", {}, svc.arm())


def test_stand_rejected_by_the_robot(tmp_path, svc):
    """rejected: StandUp returns the SDK's timeout code; BalanceStand is not sent and the robot keeps sitting."""
    stub_state.write_posture("sitting", state_file(tmp_path))
    proc = run_module("stand", {}, svc.arm(fault="rejected"))
    resp = RESPONSE.validate_python(single_response(proc))
    assert proc.returncode == 1
    assert resp.error is not None and resp.error.code == "sdk_error"
    assert resp.error.message.startswith("StandUp returned ")
    assert stub_state.read_posture(state_file(tmp_path)) == "sitting"


def test_stretch_while_sitting_fails(tmp_path, svc):
    stub_state.write_posture("sitting", state_file(tmp_path))
    proc = run_module("stretch", {}, svc.arm())
    resp = RESPONSE.validate_python(single_response(proc))
    assert proc.returncode == 1
    assert resp.error is not None
    assert resp.error.code == "sdk_error"
    assert resp.error.message == f"Stretch returned {sim.STUB_ERR_NOT_STANDING}"


def test_detect_follows_the_pose(tmp_path):
    """A chair behind the camera at the start is ahead, to the left, after a left turn (pose kept in the state file)."""
    world = stub_env(tmp_path, objects={"chair": {"x": -0.5, "y": 1.2}})
    with robot.running(world) as svc, vision.running(svc.env) as env:
        assert run_ok("detect_object", {"target": "chair"}, env).observations["object_found"] is False
        turned = run_ok("turn", {"direction": "left", "angle_deg": 90}, svc.arm(env)).state_after
        assert turned is not None and turned.imu_rpy == pytest.approx([0.0, 0.0, 1.6])  # 16 commands of 0.1 rad
        resp = run_ok("detect_object", {"target": "  Chair "}, env)
    obs = resp.observations
    assert set(obs) == {"target", "object_found", "angle_deg", "distance_m", "confidence"}
    assert (obs["target"], obs["object_found"]) == ("chair", True)
    assert obs["angle_deg"] == pytest.approx(27.5, abs=0.2)  # outside the ±20° dead zone; + is left
    assert obs["distance_m"] == pytest.approx(0.9, abs=0.05)  # lens 0.32 m ahead of the body, chair 1.2 m ahead


def test_wait_wakes_on_a_seen_object(tmp_path):
    """A wake set ends the wait at the first check that meets an entry; one that is not met waits to the end."""
    world = stub_env(tmp_path, objects={"person": {"x": 2.0, "y": 0.0}})
    wake = [{"class": "chair", "within_m": None}, {"class": "person", "within_m": 1.0}]
    with vision.running(world) as env:
        missed = run_ok("wait", {"seconds": 2}, {**env, WAKE_ON: json.dumps(wake)}).observations
        wake[1]["within_m"] = None
        woke = run_ok("wait", {"seconds": 30}, {**env, WAKE_ON: json.dumps(wake)}).observations
    assert missed["woke_on"] is None and missed["waited_s"] == pytest.approx(2.0, abs=0.2)
    assert (missed["wake_checks"], missed["wake_failed"]) == (2, 0)  # one check a second
    assert (woke["woke_on"], woke["wake_checks"], woke["wake_failed"]) == ("person", 1, 0)
    assert woke["waited_s"] < 2 and woke["distance_m"] == pytest.approx(1.68, abs=0.05)


def test_detect_not_found_is_ok(tmp_path):
    with vision.running(stub_env(tmp_path)) as env:
        resp = run_ok("detect_object", {"target": "bottle"}, env)
    assert resp.observations == {"target": "bottle", "object_found": False}


def test_detect_unsupported_object(tmp_path):
    env = stub_env(tmp_path, GO2_VISION_SOCKET=str(tmp_path / "none.sock"))
    proc = run_module("detect_object", {"target": "phone"}, env)
    resp = RESPONSE.validate_python(single_response(proc))  # not vision_unavailable: no vision call was made
    assert proc.returncode == 1
    assert resp.error is not None
    assert resp.error.code == "unsupported_object"
    assert "cell phone" in resp.error.message
    assert resp.error.message.startswith("'phone' is not a detectable object. Closest supported:")


def test_fault_crash_precedes_unsupported_object(tmp_path):
    """The fault hook fires before the body, so the target check never runs (skills/docs/skills.md)."""
    proc = run_module("detect_object", {"target": "phone"}, stub_env(tmp_path, fault="crash"))
    assert proc.returncode == faults.CRASH_EXIT_CODE
    assert proc.stdout == ""


def test_detect_unsupported_without_matches(tmp_path):
    proc = run_module("detect_object", {"target": "xqzv"}, stub_env(tmp_path))
    resp = RESPONSE.validate_python(single_response(proc))
    assert resp.error is not None
    assert resp.error.code == "unsupported_object"
    assert resp.error.message == "'xqzv' is not a detectable object."


def test_detect_without_vision_service(tmp_path):
    env = stub_env(tmp_path, GO2_VISION_SOCKET=str(tmp_path / "none.sock"))
    proc = run_module("detect_object", VALID["detect_object"], env)
    resp = RESPONSE.validate_python(single_response(proc))
    assert proc.returncode == 1
    assert resp.error is not None and resp.error.code == "vision_unavailable"
    assert resp.error.message.startswith("VisionUnavailable: no vision service at ")


def test_vision_service_exits_when_parent_dies(tmp_path):
    """The service shares the skills' orphan watchdog (contract/process.py)."""
    env = stub_env(tmp_path, GO2_PARENT_PID=str(os.getppid() or 1), GO2_VISION_SOCKET=str(tmp_path / "v.sock"))
    proc = vision.start(env)
    try:
        assert proc.wait(timeout=5) == 137
    finally:
        vision.stop(proc)


# --- faults --------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["walk", "sit", "detect_object"])
def test_fault_error(tmp_path, name):
    """walk: move; sit: single action; detect_object: camera_unavailable. Applied before any service call."""
    with vision.running(stub_env(tmp_path, fault="error")) as env:
        proc = run_module(name, VALID[name], env)
    resp = RESPONSE.validate_python(single_response(proc))
    assert proc.returncode == 1 and resp.status == "error"
    assert resp.error is not None
    if name == "detect_object":
        assert resp.error.code == "camera_unavailable"
    else:
        assert resp.error.code == "sdk_error"
        assert resp.observations["sdk_ret"] == faults.STUB_ERR_INJECTED


def test_fault_crash(tmp_path):
    proc = run_module("walk", VALID["walk"], stub_env(tmp_path, fault="crash"))
    assert proc.returncode == faults.CRASH_EXIT_CODE
    assert proc.stdout == ""


def test_fault_garbage(tmp_path):
    proc = run_module("walk", VALID["walk"], stub_env(tmp_path, fault="garbage"))
    assert proc.returncode == 0
    assert proc.stdout == GARBAGE_TEXT


# --- orphan watchdog -------------------------------------------------------------------


def test_orphan_watchdog_exits(tmp_path):
    """The watchdog is shared (contract/process.py); one skill is enough."""
    env = stub_env(tmp_path, fault="hang", GO2_PARENT_PID=str(os.getppid() or 1))
    assert int(env["GO2_PARENT_PID"]) != os.getpid()
    t0 = time.monotonic()
    proc = subprocess.run(
        [sys.executable, "-m", "skills.walk", json.dumps(VALID["walk"])],
        env=env,
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert time.monotonic() - t0 < 3.0
    assert proc.returncode == 137
    assert proc.stdout == ""
