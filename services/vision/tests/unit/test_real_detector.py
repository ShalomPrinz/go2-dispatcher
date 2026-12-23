"""RealDetector around the shared camera calls: its error types and retry log (services/vision/docs/vision.md)."""

from __future__ import annotations

import pytest

from services.sdk import camera, yolo
from services.vision.detectors.real import RealDetector
from services.vision.protocol import BadFrame, CameraUnavailable

TIMEOUT = (3104, None)


class FakeVideoClient:
    def __init__(self, *results: tuple[int, bytes | None]) -> None:
        self.results = list(results)

    def GetImageSample(self) -> tuple[int, bytes | None]:
        return self.results.pop(0)


@pytest.fixture
def detector(monkeypatch: pytest.MonkeyPatch) -> RealDetector:
    detector = RealDetector()
    detector._model = object()
    monkeypatch.setattr(camera, "decode", lambda data: None if data == b"bad" else data)
    monkeypatch.setattr(yolo, "detect", lambda model, image, targets: {t: image for t in targets})
    return detector


def test_a_retried_grab_is_logged_once(detector: RealDetector, capsys: pytest.CaptureFixture[str]) -> None:
    detector._video = FakeVideoClient(TIMEOUT, (0, b"jpeg"))
    assert detector.detect(["person"]) == {"person": b"jpeg"}
    assert capsys.readouterr().err.count("camera grab retry after attempt 1") == 1


def test_camera_and_frame_failures_have_their_error_codes(detector: RealDetector) -> None:
    detector._video = FakeVideoClient(TIMEOUT, TIMEOUT, (0, b"bad"))
    with pytest.raises(CameraUnavailable, match="GetImageSample returned 3104"):
        detector.detect(["person"])
    with pytest.raises(BadFrame):
        detector.detect(["person"])
