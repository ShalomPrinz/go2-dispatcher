"""Start-up shared by the CLI and Telegram: the composition root's planner choice and the entry points'
start-up errors (docs/running.md)."""

from __future__ import annotations

import pytest

from dispatcher import app
from dispatcher.app import MISSING_API_KEY, TEST_PLANNER_ENV, make_planner
from dispatcher.config import API_KEY_ENV
from dispatcher.context import build_prompt_surface
from dispatcher.models import RobotServiceError, StartupError
from dispatcher.registry import Registry
from dispatcher.tests.helpers import BUILTIN_SKILLS_DIR, FakeExecutor, ScriptedPlanner, make_config
from dispatcher.transports import cli


@pytest.fixture(scope="module")
def surface():
    return build_prompt_surface(Registry.load(BUILTIN_SKILLS_DIR), 5)


@pytest.fixture
def no_planner_env(monkeypatch):
    for env in API_KEY_ENV.values():
        monkeypatch.delenv(env, raising=False)
    monkeypatch.delenv(TEST_PLANNER_ENV, raising=False)
    return monkeypatch


@pytest.mark.parametrize("provider", ["anthropic", "openrouter"])
def test_missing_api_key_raises(tmp_path, surface, no_planner_env, provider):
    cfg = make_config(tmp_path, llm={"provider": provider, "model": "m"})
    with pytest.raises(StartupError) as ei:
        make_planner(cfg, surface)
    assert str(ei.value) == MISSING_API_KEY.format(env=API_KEY_ENV[provider])


def test_malformed_test_planner_raises(tmp_path, surface, no_planner_env):
    no_planner_env.setenv(TEST_PLANNER_ENV, "planner_factory")
    with pytest.raises(StartupError, match=TEST_PLANNER_ENV):
        make_planner(make_config(tmp_path), surface)


@pytest.mark.parametrize("argv", [["--config", "{cfg}", "catalog"], ["bot", "--config", "{cfg}"]])
def test_entry_point_prints_startup_error_and_returns_2(tmp_path, capsys, argv):
    # "bot" goes through cli.main to telegram_bot.main, which has its own handler
    missing = tmp_path / "nope.toml"
    assert cli.main([a.format(cfg=missing) for a in argv]) == 2
    assert capsys.readouterr().err.strip() == f"Config error: config file not found: {missing}"


class _FailingStartExecutor(FakeExecutor):
    def start_robot(self) -> None:
        raise RobotServiceError("Robot service control connection failed: refused")


def test_failed_robot_start_closes_executor(tmp_path, monkeypatch):
    # no dispatcher yet, so no shutdown hook: build_dispatcher itself stops the started robot service
    executor = _FailingStartExecutor()
    monkeypatch.setattr(app, "make_planner", lambda cfg, surface: ScriptedPlanner([], surface))
    monkeypatch.setattr(app, "_execution", lambda cfg, cwd: (executor, None))
    with pytest.raises(RobotServiceError, match="control connection failed"):
        app.build_dispatcher(make_config(tmp_path), reset_stub=False)
    assert executor.closed
