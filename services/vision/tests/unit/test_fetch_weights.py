"""fetch_weights: skip an existing file, download to the exact path, leave no partial file on failure."""

from __future__ import annotations

from pathlib import Path

import pytest

from services.vision import fetch_weights

pytest.importorskip("ultralytics")


def _patch_download(monkeypatch: pytest.MonkeyPatch, fn) -> list[Path]:
    calls: list[Path] = []

    def fake(file, **_):
        calls.append(Path(file))
        return fn(Path(file))

    monkeypatch.setattr("ultralytics.utils.downloads.attempt_download_asset", fake)
    return calls


def test_existing_file_is_not_downloaded(tmp_path, monkeypatch, capsys):
    path = tmp_path / "yolo26s.pt"
    path.write_bytes(b"x")
    calls = _patch_download(monkeypatch, lambda f: f.write_bytes(b"new"))
    assert fetch_weights.main([str(path)]) == 0
    assert calls == [] and path.read_bytes() == b"x"
    assert "already present" in capsys.readouterr().out


def test_download_lands_at_exact_path(tmp_path, monkeypatch):
    path = tmp_path / "models" / "yolo26s.pt"
    _patch_download(monkeypatch, lambda f: f.write_bytes(b"new"))
    assert fetch_weights.main([str(path)]) == 0
    assert path.read_bytes() == b"new"
    assert [p.name for p in path.parent.iterdir()] == ["yolo26s.pt"]


def test_failure_leaves_no_file(tmp_path, monkeypatch, capsys):
    path = tmp_path / "yolo26s.pt"

    def boom(f: Path):
        f.write_bytes(b"part")
        raise ConnectionError("offline")

    _patch_download(monkeypatch, boom)
    assert fetch_weights.main([str(path)]) == 1
    assert list(tmp_path.iterdir()) == []
    assert "offline" in capsys.readouterr().err


def test_unknown_name_and_relative_path(tmp_path, capsys):
    assert fetch_weights.main([str(tmp_path / "nope.pt")]) == 1
    assert "unknown model name" in capsys.readouterr().err
    assert fetch_weights.main(["models/yolo26s.pt"]) == 2
