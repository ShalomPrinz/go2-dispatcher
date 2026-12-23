"""The lease and every stop (services/robot/docs/service.md#lease): who may move the robot, until when, and the StopMove
that each way of ending a lease sends. The motion loop (motion.py) commands the
robot only while a primitive is live here."""

from __future__ import annotations

import sys
import threading
import time
import traceback
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field

from contract import wire
from services.robot import protocol
from services.robot.backends import ArmHook, SportClient

LEASE_POLL_S = 0.02  # how often the lease deadline is checked (tunable)


class Refusal(Exception):
    """A request refused with a protocol error code; ``closes``: the service closes the connection after it."""

    def __init__(self, code: str, text: str) -> None:
        super().__init__(text)
        self.code = code
        self.closes = code in protocol.CLOSING_ERRORS


@dataclass
class Lease:
    """The armed step: motion is accepted with ``token`` until ``deadline`` (LeaseControl's clock), on the one
    connection that first used it (``conn``)."""

    token: str
    deadline: float
    conn: wire.Conn | None = None


@dataclass
class Abortable:
    """What ending a lease aborts, the running primitive: ``abort`` is set under LeaseControl's lock."""

    abort: threading.Event = field(default_factory=threading.Event)
    abort_reason: str = ""


class LeaseControl:
    """The lease, the control connection and every StopMove. ``_lock`` guards them, the running primitive and the
    StopMove record, and serialises every Move and every action's commit with the abort. ``client`` is the
    service's one sport client; here it only sends StopMove. ``arm_hook`` is the backend's arm hook. ``clock`` sets
    and checks the lease deadline; StopMove timing always uses real time."""

    def __init__(self, client: SportClient, arm_hook: ArmHook, *, clock: Callable[[], float] = time.monotonic) -> None:
        self._client = client
        self._arm_hook = arm_hook
        self._clock = clock
        self._lock = threading.Lock()
        self._lease: Lease | None = None
        self._control: wire.Conn | None = None
        self._running: Abortable | None = None
        self._stops_running = 0  # StopMoves decided and not yet returned
        self._stops_done = threading.Condition(self._lock)
        self._stop_failed: protocol.StopFailure | None = None  # the lease's latest StopMove, if it failed

    def start(self) -> None:
        threading.Thread(target=self._watch_deadline, name="lease-deadline", daemon=True).start()

    # --- stopping ------------------------------------------------------------------------

    def stop_move(self, reason: str) -> tuple[int | None, float]:
        """StopMove now, from the calling thread; returns its code (None if it raised) and its time in ms."""
        with self._lock:
            self._stops_running += 1
        return self._send_stop(reason)

    def _send_stop(self, reason: str) -> tuple[int | None, float]:
        """StopMove for a stop already counted in ``_stops_running``; records it and wakes a waiting disarm."""
        t = time.monotonic()
        try:
            ret: int | None = self._client.StopMove()
        except Exception:
            traceback.print_exc(file=sys.stderr)
            ret = None
        ms = round((time.monotonic() - t) * 1000.0, 3)
        print(f"robot service: StopMove ({reason}) returned {ret} in {ms} ms", file=sys.stderr, flush=True)
        with self._lock:
            self._stop_failed = None if ret == 0 else protocol.StopFailure(reason=reason, ret=ret, stop_call_ms=ms)
            self._stops_running -= 1
            self._stops_done.notify_all()
        return ret, ms

    def _end_lease_locked(self, reason: str) -> bool:
        """End the lease and abort the running primitive (caller holds the lock); True if the lease was used."""
        used = self._lease is not None and self._lease.conn is not None
        self._lease = None
        if self._running is not None and not self._running.abort.is_set():
            self._running.abort_reason = reason
            self._running.abort.set()
        return used

    def halt(self, reason: str) -> tuple[int | None, float]:
        """End any lease and StopMove, whatever the state: the stop op, the control connection lost, the
        dispatcher gone."""
        with self._lock:
            self._end_lease_locked(reason)
            self._stops_running += 1
        return self._send_stop(reason)

    def _end_lease(self, reason: str, *, conn: wire.Conn | None = None, lease: Lease | None = None) -> None:
        """End the lease (only if bound to ``conn``, or only if it is ``lease``, when given); StopMove if it was
        used for motion."""
        with self._lock:
            current = self._lease
            if (
                current is None
                or (conn is not None and current.conn is not conn)
                or (lease is not None and lease is not current)
            ):
                return
            used = self._end_lease_locked(reason)
            if used:
                self._stops_running += 1  # counted under the lock, so a disarm waits for it
        if used:
            self._send_stop(reason)

    def shutdown(self) -> None:
        self._end_lease("service stopping")

    # --- control connection ----------------------------------------------------------------

    def claim_control(self, conn: wire.Conn) -> bool:
        with self._lock:
            if self._control is not None:
                return False
            self._control = conn
            return True

    def is_control(self, conn: wire.Conn) -> bool:
        with self._lock:
            return self._control is conn

    def connection_closed(self, conn: wire.Conn) -> None:
        """A connection is gone: the control connection stops the robot always, the lease's only if used."""
        with self._lock:
            control = self._control is conn
            if control:
                self._control = None
        if control:
            self.halt("control connection closed")
        else:
            self._end_lease("lease connection closed", conn=conn)

    def arm(self, token: str, timeout_s: float) -> None:
        """End any lease and install the new one, with the backend's arm hook around the end; a ValueError from
        ``arm_hook.arm`` leaves no lease."""
        with self._lock:
            self._stop_failed = None
            self._arm_hook.clear()
        self._end_lease("re-armed")
        with self._lock:
            self._arm_hook.arm()
            self._lease = Lease(token=token, deadline=self._clock() + timeout_s)

    def disarm(self) -> protocol.StopFailure | None:
        """End the lease, wait for every StopMove already decided, and return the lease's latest if it failed."""
        self._end_lease("disarmed")
        with self._lock:
            self._stops_done.wait_for(lambda: self._stops_running == 0)
            return self._stop_failed

    def _watch_deadline(self) -> None:
        while True:
            time.sleep(LEASE_POLL_S)
            self.end_expired_lease()

    def end_expired_lease(self) -> bool:
        """End the lease if its deadline has passed; True if it did. The deadline thread calls it every
        LEASE_POLL_S."""
        with self._lock:
            lease = self._lease
            expired = lease is not None and self._clock() >= lease.deadline
        if expired:
            print("robot service: lease deadline passed", file=sys.stderr, flush=True)
            self._end_lease("lease deadline", lease=lease)
        return expired

    # --- the running primitive ---------------------------------------------------------------

    @contextmanager
    def admit(self, conn: wire.Conn, token: object, primitive: Abortable) -> Iterator[None]:
        """Bind the lease to ``conn`` and make ``primitive`` the one its end aborts; raises Refusal without a valid
        lease. The body, which queues the primitive, runs under the lock."""
        with self._lock:
            lease = self._lease
            if lease is None:
                raise Refusal(protocol.ERR_NO_LEASE, "no lease is armed for this step")
            if token != lease.token:
                raise Refusal(protocol.ERR_NO_LEASE, "the token does not match the armed lease")
            if lease.conn is not None and lease.conn is not conn:
                raise Refusal(protocol.ERR_NO_LEASE, "another connection holds the lease")
            if self._clock() >= lease.deadline:
                raise Refusal(protocol.ERR_NO_LEASE, "the lease deadline has passed")
            lease.conn = conn
            self._running = primitive
            yield

    @contextmanager
    def live(self, primitive: Abortable) -> Iterator[bool]:
        """Hold the lock around one Move or an action's commit; yields False if ``primitive`` was aborted. No lease
        can end inside, so nothing sent inside follows its StopMove."""
        with self._lock:
            yield not primitive.abort.is_set()

    def finished(self, primitive: Abortable) -> None:
        """``primitive`` is over: ending the lease no longer aborts it."""
        with self._lock:
            if self._running is primitive:
                self._running = None
