"""``go2 fetch-weights``: runs the vision downloader as a subprocess for ``robot.yolo_weights`` (docs/running.md)."""

from __future__ import annotations

import subprocess
import sys

import pytest

from dispatcher import app
from dispatcher.transports import cli


@pytest.fixture
def calls(monkeypatch):
    seen: list[dict] = []

    def fake_run(argv, **kwargs):
        seen.append({"argv": argv, **kwargs})
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(app.subprocess, "run", fake_run)
    return seen


def test_runs_downloader_with_absolute_weights_path(tmp_path, calls):
    config = tmp_path / "config.toml"
    config.write_text('[robot]\nyolo_weights = "models/custom.pt"\n', encoding="utf-8")
    assert cli.main(["--config", str(config), "fetch-weights"]) == 0
    (call,) = calls
    assert call["argv"] == [sys.executable, "-m", "services.vision.fetch_weights", str(tmp_path / "models/custom.pt")]
    assert call["cwd"] == tmp_path
    assert "stdout" not in call and "stderr" not in call  # inherited: the downloader's progress reaches the terminal


def test_passes_exit_code_through(tmp_path, monkeypatch):
    config = tmp_path / "config.toml"
    config.write_text("", encoding="utf-8")
    monkeypatch.setattr(app.subprocess, "run", lambda argv, **kw: subprocess.CompletedProcess(argv, 1))
    assert cli.main(["--config", str(config), "fetch-weights"]) == 1
