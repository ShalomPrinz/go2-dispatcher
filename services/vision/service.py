"""The vision service (services/vision/docs/vision.md): a long-running process that loads the detector once, warms it
up and answers detect_object's requests on a Unix socket. Reads the camera only; never commands motion.

    python -m services.vision.service

Started and stopped by the dispatcher; prints one ``ready`` line on stdout once it accepts requests."""

from __future__ import annotations

import os
import signal
import sys
import traceback
from collections.abc import Sequence
from multiprocessing.connection import Listener
from types import FrameType
from typing import NoReturn, Protocol

from contract import backend, process, wire
from contract.env import VISION_SOCKET
from services.vision import protocol
from services.vision.protocol import DetectResult

REQUEST_WAIT_S = 1.0  # a connection that sends no request in this time is dropped (tunable)
SOCKET_MODE = 0o600
EXIT_CONFIG_ERROR = 2


class Detector(Protocol):
    def warm_up(self) -> None: ...

    def detect(self, targets: Sequence[str]) -> dict[str, DetectResult]: ...


def _real() -> Detector:
    from services.vision.detectors.real import RealDetector

    return RealDetector()


def _stub() -> Detector:
    from services.vision.detectors.stub import StubDetector

    return StubDetector()


def make_detector() -> Detector:
    """The configured backend's detector; raises BackendNotConfigured."""
    return backend.select({"real": _real, "stub": _stub})()


def handle(conn: wire.Conn, detector: Detector) -> None:
    """Answer one request on ``conn``; a client that is gone or silent is dropped."""
    try:
        if not conn.poll(REQUEST_WAIT_S):
            return
        request = wire.decode(conn.recv_bytes(protocol.MAX_MESSAGE_BYTES))
    except (OSError, EOFError, ValueError):
        traceback.print_exc(file=sys.stderr)
        return
    try:
        targets = request["targets"]
        if not (isinstance(targets, list) and targets and all(isinstance(t, str) for t in targets)):
            raise TypeError("targets is not a non-empty list of strings")
        reply = protocol.ok_reply(detector.detect(list(dict.fromkeys(targets))))
    except Exception as e:
        traceback.print_exc(file=sys.stderr)
        reply = protocol.error_reply(e)
    try:
        conn.send_bytes(wire.encode(reply))
    except OSError:
        traceback.print_exc(file=sys.stderr)


def _on_sigterm(signum: int, frame: FrameType | None) -> NoReturn:
    raise SystemExit(0)


def main() -> None:
    process.capture_stdout()
    process.start_orphan_watchdog()
    path = os.environ.get(VISION_SOCKET, "")
    if not path:
        print(f"vision service: {VISION_SOCKET} is not set", file=sys.stderr)
        sys.exit(EXIT_CONFIG_ERROR)
    try:
        detector = make_detector()
    except backend.BackendNotConfigured as e:
        print(f"vision service: {e}", file=sys.stderr)
        sys.exit(EXIT_CONFIG_ERROR)
    try:
        detector.warm_up()
    except Exception:  # each request retries the part that failed and reports its error code
        traceback.print_exc(file=sys.stderr)
    if os.path.exists(path):  # left by a service that was killed
        os.unlink(path)
    signal.signal(signal.SIGTERM, _on_sigterm)
    with Listener(path, family=wire.FAMILY) as listener:  # closing it removes the socket file
        os.chmod(path, SOCKET_MODE)
        process.write_raw_stdout(protocol.READY_LINE + "\n")
        print(f"vision service: ready on {path}", file=sys.stderr, flush=True)
        while True:
            with listener.accept() as conn:
                handle(conn, detector)


if __name__ == "__main__":
    main()
