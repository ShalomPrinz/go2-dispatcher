"""The vision service protocol in process: replies, error codes, a silent service (services/vision/docs/vision.md)."""

from __future__ import annotations

import threading
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from multiprocessing import Pipe
from multiprocessing.connection import Listener

import pytest

from contract import wire
from contract.schema import ErrorCode
from services.vision import client, protocol, service
from services.vision.protocol import CameraUnavailable, DetectResult, VisionUnavailable


class FakeDetector:
    def warm_up(self) -> None:
        pass

    def __init__(self) -> None:
        self.calls: list[list[str]] = []

    def detect(self, targets: Sequence[str]) -> dict[str, DetectResult]:
        self.calls.append(list(targets))
        if "cup" in targets:
            raise CameraUnavailable("GetImageSample returned 3104")
        return {
            t: DetectResult(found=True, angle_deg=12.5, distance_m=2.0, confidence=0.7)
            if t == "chair"
            else DetectResult(found=False)
            for t in targets
        }


@contextmanager
def serving(path, answer: bool, detector: FakeDetector | None = None) -> Iterator[None]:
    """Serve one connection; a silent server holds it open until the block ends. Exit waits for the socket to close."""
    listener = Listener(str(path), family=wire.FAMILY)
    done = threading.Event()

    def run() -> None:
        with listener, listener.accept() as conn:
            if answer:
                service.handle(conn, detector or FakeDetector())
            else:
                done.wait(5.0)  # answer nothing

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    try:
        yield
    finally:
        done.set()
        thread.join(5.0)  # the listener is closed and its socket file removed before the path is reused


def ask(path, target: str, wait_s: float = 2.0) -> DetectResult:
    with client.connect(str(path)) as conn:
        return client.detect(conn, target, wait_s)


def test_result_and_error_round_trip(tmp_path):
    path = tmp_path / "v.sock"
    with serving(path, answer=True):
        assert ask(path, "chair") == DetectResult(found=True, angle_deg=12.5, distance_m=2.0, confidence=0.7)
    with serving(path, answer=True), pytest.raises(protocol.ServiceError) as err:
        ask(path, "cup")
    assert err.value.code == ErrorCode.CAMERA_UNAVAILABLE
    assert protocol.error_message(err.value) == "CameraUnavailable: GetImageSample returned 3104"


def test_several_targets_one_request_one_detector_call(tmp_path):
    path, detector = tmp_path / "v.sock", FakeDetector()
    with serving(path, answer=True, detector=detector), client.connect(str(path)) as conn:
        results = client.detect_many(conn, ["chair", "bottle", "chair"], 2.0)
    assert results == {
        "chair": DetectResult(found=True, angle_deg=12.5, distance_m=2.0, confidence=0.7),
        "bottle": DetectResult(found=False),
    }
    assert detector.calls == [["chair", "bottle"]]  # one call (one frame), duplicates dropped
    with serving(path, answer=True), pytest.raises(protocol.ServiceError):  # one error answers the whole request
        with client.connect(str(path)) as conn:
            client.detect_many(conn, ["chair", "cup"], 2.0)


def test_silent_service_is_vision_unavailable(tmp_path):
    path = tmp_path / "v.sock"
    with serving(path, answer=False), pytest.raises(VisionUnavailable, match="no reply within 0.2s"):
        ask(path, "chair", wait_s=0.2)


@pytest.mark.parametrize(
    "result",
    [
        {"found": True, "position": "left", "distance_m": 2.0, "confidence": 0.7},  # an old service
        {"found": True, "angle_deg": True, "distance_m": 2.0, "confidence": 0.7},
        {"found": True, "angle_deg": float("nan"), "distance_m": 2.0, "confidence": 0.7},
        {"found": True, "distance_m": 2.0, "confidence": 0.7},
    ],
)
def test_parse_reply_rejects_a_found_result_without_an_angle(result):
    with pytest.raises(VisionUnavailable, match="malformed reply"):
        protocol.parse_reply({"results": {"chair": result}}, ["chair"])


@pytest.mark.parametrize("reply", [{"found": False}, {"results": {}}, {"results": {"cup": {"found": False}}}])
def test_parse_reply_rejects_an_old_or_mismatched_reply(reply):
    with pytest.raises(VisionUnavailable, match="malformed reply"):
        protocol.parse_reply(reply, ["chair"])


def serve_raw(body: bytes) -> tuple[dict | None, FakeDetector]:
    """Send ``body`` to ``handle`` over a pipe; the decoded reply, or None when the service closed without one."""
    detector = FakeDetector()
    near, far = Pipe()
    near.send_bytes(body)
    with near, far:
        service.handle(far, detector)
        far.close()
        try:
            return wire.decode(near.recv_bytes()), detector
        except EOFError:
            return None, detector


@pytest.mark.parametrize(
    "request_body",
    [{"targets": []}, {"targets": "chair"}, {"targets": ["chair", 3]}, {"targets": [None]}, {}],
)
def test_malformed_request_is_a_detector_error_and_never_reaches_the_detector(request_body):
    reply, detector = serve_raw(wire.encode(request_body))
    assert reply is not None
    assert reply["error"]["code"] == str(ErrorCode.DETECTOR_ERROR)
    assert detector.calls == []


@pytest.mark.parametrize("body", [b"{not json", b"[]", b"\xff"])
def test_undecodable_body_gets_no_reply(body):
    reply, detector = serve_raw(body)
    assert reply is None  # the service closes the connection without answering
    assert detector.calls == []
