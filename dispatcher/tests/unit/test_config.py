"""Config unit tests (tests/docs/testing.md)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from contract.stub import parse_objects
from dispatcher.config import (
    Config,
    build_config,
    load_config,
    load_config_and_env,
    load_env_file,
    load_stub_room,
    parse_env_text,
    stub_room_names,
)
from dispatcher.models import ConfigError
from dispatcher.transports import cli
from tests.helpers import REPO_ROOT


def write(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


# --- loading ------------------------------------------------------------------


def test_defaults_load_without_file(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    cfg = load_config(None)
    assert isinstance(cfg, Config)
    assert cfg.base_dir == tmp_path.resolve()
    assert cfg.loop.planning_horizon == 5
    assert cfg.robot.backend == "stub"
    assert cfg.log.dir == tmp_path.resolve() / "logs"
    assert cfg.run_log_dir == cfg.log.dir / "anthropic" / "stub"
    assert cfg.log.dir.is_dir()
    err = capsys.readouterr().err
    assert err.count("\n") == 1 and "config.toml" in err


def test_explicit_missing_config_is_error(tmp_path):
    with pytest.raises(ConfigError):
        load_config(tmp_path / "nope.toml")


def test_unknown_key_named(tmp_path):
    p = write(tmp_path / "c.toml", "[loop]\nplanning_horizon = 3\nbogus_key = 1\n")
    with pytest.raises(ConfigError, match="loop.bogus_key: unknown key"):
        load_config(p)


def test_invalid_toml(tmp_path):
    p = write(tmp_path / "c.toml", "[loop\n")
    with pytest.raises(ConfigError):
        load_config(p)


def test_relative_paths_resolve_against_config_folder(tmp_path, monkeypatch):
    sub = tmp_path / "conf"
    sub.mkdir()
    abs_weights = tmp_path / "w.pt"
    write(
        sub / "config.toml",
        f'[skills]\ndir = "myskills"\n[log]\ndir = "logs"\n'
        f'[stub]\nstate_file = "st/state.json"\n'
        f'[robot]\nyolo_weights = "{abs_weights}"\n',
    )
    monkeypatch.chdir(tmp_path)
    cfg = load_config(Path("conf/config.toml"))
    base = sub.resolve()
    assert cfg.base_dir == base
    assert cfg.skills.dir == base / "myskills"
    assert cfg.log.dir == base / "logs"
    assert cfg.stub.state_file == base / "st/state.json"
    assert cfg.robot.yolo_weights == abs_weights  # absolute kept
    assert cfg.log.dir.is_dir()


def test_overrides_dotted_keys(tmp_path):
    cfg = build_config({}, tmp_path, {"robot.backend": "stub", "loop.planning_horizon": 2})
    assert cfg.loop.planning_horizon == 2


def test_fault_override_with_real_backend_is_error(tmp_path):
    with pytest.raises(ConfigError, match="faults"):
        build_config(
            {},
            tmp_path,
            {
                "robot.backend": "real",
                "robot.network_interface": "eth0",
                "stub.faults": [{"step": 2, "kind": "hang"}],
            },
        )


def test_example_config_is_valid(tmp_path):
    cfg = load_config(REPO_ROOT / "config.example.toml")
    assert cfg == build_config({}, REPO_ROOT)


# --- validation rules (docs/configuration.md) --------------------------------------------------


def ok(tmp_path, data):
    return build_config(data, tmp_path)


def bad(tmp_path, data, match=None):
    with pytest.raises(ConfigError, match=match):
        build_config(data, tmp_path)


def test_real_backend_requires_interface(tmp_path):
    bad(tmp_path, {"robot": {"backend": "real"}}, "network_interface")
    bad(tmp_path, {"robot": {"backend": "real", "network_interface": "  "}}, "network_interface")
    ok(tmp_path, {"robot": {"backend": "real", "network_interface": "enp0s31f6"}})


@pytest.mark.parametrize("kind", ["error", "hang", "crash", "garbage"])
def test_fault_kinds_valid(tmp_path, kind):
    ok(tmp_path, {"stub": {"faults": [{"step": 1, "kind": kind}]}})


@pytest.mark.parametrize(
    "fault",
    [
        {"step": 1, "kind": "explode"},
        {"step": 0, "kind": "error"},
    ],
)
def test_fault_invalid(tmp_path, fault):
    bad(tmp_path, {"stub": {"faults": [fault]}}, "stub.faults")


def test_fault_steps_unique(tmp_path):
    bad(tmp_path, {"stub": {"faults": [{"step": 2, "kind": "error"}, {"step": 2, "kind": "hang"}]}}, "unique")


def test_objects(tmp_path):
    objects = {"chair": {"x": 2.0, "y": -1.0}, "cell phone": {"x": 1, "y": 0.5, "height_m": 0.15}}
    assert ok(tmp_path, {"stub": {"objects": objects}}).stub.objects == objects
    bad(tmp_path, {"stub": {"objects": {"phone": {"x": 1.0, "y": 0.0}}}}, "phone")
    bad(tmp_path, {"stub": {"objects": {"chair": {"y": 0.0}}}}, "stub.objects: .*'chair'")
    bad(tmp_path, {"stub": {"objects": {"cell phone": {"x": 1.0, "y": 0.0}}}}, "'cell phone' needs height_m")
    bad(tmp_path, {"stub": {"detections": {"chair": "center:near"}}}, "stub.detections: unknown key")


def test_room_resolves_to_its_objects(tmp_path):
    cfg = ok(tmp_path, {"stub": {"room": "bottle_ahead"}})
    assert cfg.stub.room == "bottle_ahead"
    assert cfg.stub.objects == {"bottle": {"x": 3.0, "y": 0.0}}


def test_room_rules(tmp_path):
    bad(tmp_path, {"stub": {"room": "empty", "objects": {"chair": {"x": 1.0, "y": 0.0}}}}, "mutually exclusive")
    bad(tmp_path, {"stub": {"room": "nope"}}, "unknown room 'nope'; available: .*bottle_ahead, cluttered")
    real = {"backend": "real", "network_interface": "eth0"}
    bad(tmp_path, {"robot": real, "stub": {"room": "empty"}}, 'stub.room must be empty when robot.backend = "real"')


def test_room_flag_replaces_the_configs_world(tmp_path):
    args = cli._parser().parse_args(["--room", "dog_behind", "catalog"])
    data = {"stub": {"room": "empty", "objects": {}}, "log": {"dir": "logs"}}
    assert build_config(data, tmp_path, cli._overrides(args)).stub.room == "dog_behind"
    data = {"stub": {"objects": {"chair": {"x": 1.0, "y": 0.0}}}}
    assert build_config(data, tmp_path, cli._overrides(args)).stub.objects == {
        "dog": {"x": -2.5, "y": 0.3, "height_m": 0.5}
    }
    empty = cli._overrides(cli._parser().parse_args(["--room", "", "catalog"]))
    assert build_config(data, tmp_path, empty).stub.objects == {"chair": {"x": 1.0, "y": 0.0}}


def test_every_shipped_room_parses():
    names = stub_room_names()
    assert {"bottle_ahead", "cluttered", "empty", "dog_behind"} <= set(names)
    for name in names:
        room = load_stub_room(name)
        assert room.description.strip()
        parse_objects(room.objects)


@pytest.mark.parametrize(
    "section,key",
    [
        ("loop", "planning_horizon"),
        ("loop", "max_failures"),
        ("loop", "max_llm_calls"),
        ("loop", "context_history_k"),
        ("llm", "max_tokens"),
    ],
)
def test_integers_at_least_one(tmp_path, section, key):
    ok(tmp_path, {section: {key: 1}})
    bad(tmp_path, {section: {key: 0}}, f"{section}.{key}")


@pytest.mark.parametrize(
    "section,key",
    [
        ("loop", "task_time_limit_s"),
        ("llm", "request_timeout_s"),
        ("stub", "time_scale"),
    ],
)
def test_floats_positive(tmp_path, section, key):
    ok(tmp_path, {section: {key: 0.001}})
    bad(tmp_path, {section: {key: 0}}, f"{section}.{key}")


@pytest.mark.parametrize(
    "section,key",
    [
        ("motion_budget", "max_distance_m"),
        ("motion_budget", "max_rotation_deg"),
    ],
)
def test_floats_non_negative(tmp_path, section, key):
    ok(tmp_path, {section: {key: 0.0}})
    bad(tmp_path, {section: {key: -0.1}}, f"{section}.{key}")


def test_llm_thinking(tmp_path):
    ok(tmp_path, {"llm": {"thinking": "between_tools"}})
    ok(tmp_path, {"llm": {"thinking": "adaptive"}})
    bad(tmp_path, {"llm": {"thinking": "disabled"}}, "thinking")


def test_llm_provider(tmp_path):
    ok(tmp_path, {"llm": {"provider": "openrouter", "model": "vendor/model:free"}})
    bad(tmp_path, {"llm": {"provider": "openrouter"}}, "llm.model is required")
    bad(tmp_path, {"llm": {"provider": "openai", "model": "m"}}, "provider")


def test_backoff_values_non_negative(tmp_path):
    ok(tmp_path, {"llm": {"infra_backoff_s": [0.0, 0.0]}})
    bad(tmp_path, {"llm": {"infra_backoff_s": [1.0, -1.0]}}, "infra_backoff_s")


# --- .env ---------------------------------------------------------------------


def test_env_parsing():
    text = (
        "# comment\n"
        "\n"
        "A=1\n"
        "export B=two\n"
        'C="double quoted"\n'
        "D='single quoted'\n"
        "E=\"mismatched'\n"
        'F="""x"""\n'
        "  G = spaced  \n"
        "H=a=b\n"
        "I=$A\n"
        "  # indented comment\n"
        "no_equals_line\n"
        "J=\n"
    )
    env = parse_env_text(text)
    assert env == {
        "A": "1",
        "B": "two",
        "C": "double quoted",
        "D": "single quoted",
        "E": "\"mismatched'",
        "F": '""x""',
        "G": "spaced",
        "H": "a=b",
        "I": "$A",
        "J": "",
    }


def test_real_env_overrides_dotenv(tmp_path, monkeypatch):
    write(tmp_path / ".env", "GO2_T1_REAL=from_file\nGO2_T1_FILE_ONLY='from file'\n")
    monkeypatch.setenv("GO2_T1_REAL", "from_env")
    monkeypatch.delenv("GO2_T1_FILE_ONLY", raising=False)
    try:
        applied = load_env_file(tmp_path)
        assert os.environ["GO2_T1_REAL"] == "from_env"
        assert os.environ["GO2_T1_FILE_ONLY"] == "from file"
        assert applied == {"GO2_T1_FILE_ONLY": "from file"}
    finally:
        os.environ.pop("GO2_T1_FILE_ONLY", None)


def test_dotenv_missing_is_fine(tmp_path):
    assert load_env_file(tmp_path) == {}


def test_load_config_and_env_reads_dotenv_from_base_dir(tmp_path, monkeypatch):
    sub = tmp_path / "conf"
    sub.mkdir()
    write(sub / "config.toml", "")
    write(sub / ".env", "export GO2_T1_BASE=yes\n")
    monkeypatch.delenv("GO2_T1_BASE", raising=False)
    try:
        cfg = load_config_and_env(sub / "config.toml")
        assert cfg.base_dir == sub.resolve()
        assert os.environ["GO2_T1_BASE"] == "yes"
    finally:
        os.environ.pop("GO2_T1_BASE", None)


FLOAT_FIELDS = [
    ("llm", "request_timeout_s"),
    ("loop", "task_time_limit_s"),
    ("motion_budget", "max_distance_m"),
    ("motion_budget", "max_rotation_deg"),
    ("stub", "time_scale"),
]


# All float fields share one annotated type (config.py): every bad value on one field, and
# every field with one bad value, instead of the cross product.
@pytest.mark.parametrize("value", [True, "1.5", float("inf"), float("nan")])
def test_float_value_rejected(tmp_path, value):
    bad(tmp_path, {"stub": {"time_scale": value}}, "stub.time_scale")


@pytest.mark.parametrize("section,key", FLOAT_FIELDS)
def test_float_field_is_strict(tmp_path, section, key):
    bad(tmp_path, {section: {key: True}}, f"{section}.{key}")


@pytest.mark.parametrize("value", [True, float("nan")])
def test_backoff_values_strict_and_finite(tmp_path, value):
    bad(tmp_path, {"llm": {"infra_backoff_s": [1.0, value]}}, "infra_backoff_s")


@pytest.mark.parametrize("section,key", FLOAT_FIELDS)
def test_float_fields_accept_int(tmp_path, section, key):
    cfg = ok(tmp_path, {section: {key: 2}})
    v = getattr(getattr(cfg, section), key)
    assert v == 2.0 and type(v) is float


def test_float_rejections_from_toml(tmp_path):
    path = write(tmp_path / "config.toml", "[stub]\ntime_scale = nan\n")
    with pytest.raises(ConfigError, match="stub.time_scale"):
        load_config(path)
