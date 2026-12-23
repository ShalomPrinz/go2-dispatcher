"""One client connection of the robot service (services/robot/docs/service.md#robot-service): requests in, replies and
the state stream out."""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from dataclasses import asdict

from contract import wire
from services.robot import protocol
from services.robot.service import fields
from services.robot.service.lease import Refusal
from services.robot.service.motion import Job, Motion
from services.robot.state_store import StateStore

EOF_POLL_S = 0.02  # how often a skill connection is checked for EOF while its primitive runs (tunable)


def _send(conn: wire.Conn, msg: dict) -> bool:
    try:
        conn.send_bytes(wire.encode(msg))
        return True
    except (OSError, ValueError):
        return False


def stream(conn: wire.Conn, store: StateStore, period_s: float) -> None:
    """Send each new message at most once per ``period_s`` and every link change, until the client goes."""
    link, _ = store.link()
    if not _send(conn, protocol.message("subscribed", period_ms=round(period_s * 1000.0, 3), link=link)):
        return
    sent_seq = 0
    while True:
        time.sleep(period_s)
        now, rx_mono = store.link()
        if now != link:
            link = now
            if not _send(conn, protocol.message("link", link=link, rx_mono=rx_mono)):
                return
        reading = store.read()
        if reading is not None and reading.state.seq != sent_seq:
            sent_seq = reading.state.seq or 0
            if not _send(conn, protocol.state_message("sample", reading)):
                return


def run_primitive(conn: wire.Conn, motion: Motion, request: dict, run: Callable[[Job], dict]) -> dict | None:
    """Run a primitive for this connection and return its reply; None if the connection closed meanwhile
    (the lease then ends and the robot stops)."""
    job = motion.submit(conn, request.get("token"), run)
    while not job.done.wait(EOF_POLL_S):
        try:
            if not conn.poll():
                continue
            conn.recv_bytes(protocol.MAX_MESSAGE_BYTES)
        except (OSError, EOFError):
            return None
        raise Refusal(protocol.ERR_BAD_REQUEST, "a request arrived while a primitive ran")
    return job.reply


def _handle(conn: wire.Conn, request: dict, store: StateStore, backend_name: str, motion: Motion) -> dict | None:
    """The reply to one request; None when the connection is done. Raises Refusal or ValueError (bad_request)."""
    op = request.get("op")
    if op == "hello":
        if request.get("role") == protocol.ROLE_CONTROL and not motion.lease.claim_control(conn):
            raise Refusal(protocol.ERR_BUSY, "a control connection is already open")
        return protocol.message("hello", backend=backend_name, pid=os.getpid())
    if op == "state":
        wait_s = min(fields.number(request, "wait_ms") / 1000.0, protocol.MAX_STATE_WAIT_S)
        return protocol.state_message("state", store.read(fields.min_seq(request), wait_s))
    if op == "subscribe":
        period_s = max(fields.number(request, "period_ms") / 1000.0, protocol.MIN_STREAM_PERIOD_S)
        stream(conn, store, period_s)
        return None
    if op == "ping":
        return protocol.message("pong")
    if op == "stop":
        ret, ms = motion.lease.halt("stop requested")
        return protocol.message("stop_sent", ret=ret, stop_call_ms=ms)
    if op in ("arm", "disarm"):
        if not motion.lease.is_control(conn):
            raise ValueError(f"{op} is accepted only on the control connection")
        if op == "disarm":
            failed = motion.lease.disarm()
            return protocol.message("disarmed", stop_failed=None if failed is None else asdict(failed))
        token = request.get("token")
        if not isinstance(token, str) or not token:
            raise ValueError(f"token must be a non-empty string, got {token!r}")
        timeout_s = fields.timeout(request, "timeout_s")
        motion.lease.arm(token, timeout_s)
        return protocol.message("armed", token=token, timeout_s=timeout_s)
    if op == "move":
        vx, vy, vyaw = (fields.finite(request, k) for k in ("vx", "vy", "vyaw"))
        duration_s, target = fields.timeout(request, "duration_s"), fields.move_target(request)
        if target is not None and target.yaw_rad is not None and vyaw == 0:
            raise ValueError("a yaw target needs a non-zero vyaw")
        if target is not None and target.distance_m is not None and (vx, vy) == (0, 0):
            raise ValueError("a distance target needs a non-zero vx or vy")
        run = motion.move(vx, vy, vyaw, duration_s, target)
        return run_primitive(conn, motion, request, run)
    if op == "action":
        name = request.get("name")
        if name not in protocol.ACTIONS:
            raise ValueError(f"name must be one of {', '.join(protocol.ACTIONS)}, got {name!r}")
        return run_primitive(conn, motion, request, motion.action(name))
    raise ValueError(f"unknown op {op!r}")


def serve(conn: wire.Conn, store: StateStore, backend_name: str, motion: Motion) -> None:
    """Answer requests on one persistent connection until the client closes it; a bad request closes it.
    However it ends, a lease bound to it ends (StopMove), and the control connection's end stops the robot."""
    try:
        with conn:
            while True:
                try:
                    request = wire.decode(conn.recv_bytes(protocol.MAX_MESSAGE_BYTES))
                except (OSError, EOFError):
                    return
                except ValueError as e:
                    _send(conn, protocol.error_message(protocol.ERR_BAD_REQUEST, f"not a JSON object: {e}"))
                    return
                if request.get("v") != protocol.PROTOCOL_VERSION:
                    text = f"protocol version {request.get('v')!r} is not {protocol.PROTOCOL_VERSION}"
                    _send(conn, protocol.error_message(protocol.ERR_PROTOCOL_VERSION, text))
                    return
                try:
                    reply = _handle(conn, request, store, backend_name, motion)
                except Refusal as e:
                    if not _send(conn, protocol.error_message(e.code, str(e))) or e.closes:
                        return
                    continue
                except ValueError as e:
                    _send(conn, protocol.error_message(protocol.ERR_BAD_REQUEST, str(e)))
                    return
                if reply is None or not _send(conn, reply):
                    return
    finally:
        motion.lease.connection_closed(conn)
