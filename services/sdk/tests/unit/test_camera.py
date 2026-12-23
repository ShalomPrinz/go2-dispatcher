"""The camera grab: one retry on a failed grab (services/vision/docs/vision.md)."""

from __future__ import annotations

import pytest

from services.sdk import camera

TIMEOUT_CODE = 3104


class FakeVideoClient:
    def __init__(self, *results: tuple[int, bytes | None]) -> None:
        self.results = list(results)

    def GetImageSample(self) -> tuple[int, bytes | None]:
        return self.results.pop(0)


def test_first_success_is_not_retried() -> None:
    client, failed = FakeVideoClient((0, b"jpeg"), (0, b"second")), []
    assert camera.grab(client, lambda *f: failed.append(f)) == b"jpeg"
    assert len(client.results) == 1 and failed == []


def test_second_attempt_succeeds_and_the_first_is_reported() -> None:
    client, failed = FakeVideoClient((TIMEOUT_CODE, None), (0, b"jpeg")), []
    assert camera.grab(client, lambda *f: failed.append(f)) == b"jpeg"
    assert failed == [(1, f"GetImageSample returned {TIMEOUT_CODE}")]


def test_both_attempts_fail_with_the_last_reason() -> None:
    client = FakeVideoClient((TIMEOUT_CODE, None), (3103, None), (0, b"third"))
    with pytest.raises(camera.GrabFailed, match="GetImageSample returned 3103"):
        camera.grab(client, lambda *f: None)
    assert len(client.results) == 1
