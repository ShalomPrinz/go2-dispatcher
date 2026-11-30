"""RealDetector's camera grab: one retry on a failed grab (services/vision/docs/vision.md)."""

from __future__ import annotations

import pytest

from services.vision.detectors.real import RealDetector
from services.vision.protocol import CameraUnavailable

TIMEOUT_CODE = 3104


class FakeVideoClient:
    def __init__(self, results: list[tuple[int, bytes | None]]) -> None:
        self.results = list(results)
        self.calls = 0

    def GetImageSample(self) -> tuple[int, bytes | None]:
        self.calls += 1
        return self.results.pop(0)


def _detector(client: FakeVideoClient, monkeypatch: pytest.MonkeyPatch) -> RealDetector:
    detector = RealDetector()
    monkeypatch.setattr(detector, "_video_client", lambda: client)
    return detector


def test_second_attempt_succeeds(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    client = FakeVideoClient([(TIMEOUT_CODE, None), (0, b"jpeg")])
    assert _detector(client, monkeypatch)._grab() == b"jpeg"
    assert client.calls == 2
    assert "camera grab retry" in capsys.readouterr().err


def test_both_attempts_fail_with_the_last_code(monkeypatch: pytest.MonkeyPatch) -> None:
    client = FakeVideoClient([(TIMEOUT_CODE, None), (3103, None)])
    with pytest.raises(CameraUnavailable, match="GetImageSample returned 3103"):
        _detector(client, monkeypatch)._grab()
    assert client.calls == 2


def test_first_success_is_not_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    client = FakeVideoClient([(0, b"jpeg")])
    assert _detector(client, monkeypatch)._grab() == b"jpeg"
    assert client.calls == 1
