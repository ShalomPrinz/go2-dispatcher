"""What the transport thread and the task thread share about one task (dispatcher/docs/loop-and-context.md)."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Literal

from .runlog.events import StopMove, StopRequested
from .runlog.writer import RunLog

__all__ = ["Phase", "StopGate"]

Phase = Literal["starting", "llm_call", "step", "between", "ending"]


class StopGate:
    """One per task: its phase, its stop event and the plain log, without the observers. The task thread sets the
    phase, opens and closes the gate; ``request`` and ``write`` are safe from any thread."""

    def __init__(self) -> None:
        self.event = threading.Event()  # set by a stop request; the loop, planner and executor watch it
        self._lock = threading.Lock()
        self._phase: Phase = "starting"  # a stop is honoured from here on
        self._log: RunLog | None = None
        self._pending: StopRequested | None = None  # the first stop before the log opened

    # --- any thread ------------------------------------------------------------------------------

    def request(self, source: str) -> tuple[StopRequested, bool] | None:
        """Set the stop event; ``None`` if the task is already ending. Returns the record and whether it was
        written: without a log yet it is kept for ``open``."""
        with self._lock:
            if self._phase == "ending":
                return None
            self.event.set()
            record = StopRequested(source, self._phase)
            if self._log is not None:
                self._log.emit(record)
                return record, True
            if self._pending is None:
                self._pending = record
            return record, False

    def write(self, record: StopMove) -> bool:
        """Write ``record`` to the log if it is open; returns whether it was."""
        with self._lock:
            if self._log is None:
                return False
            self._log.emit(record)
            return True

    # --- the task thread --------------------------------------------------------------------------

    def open(self, log: RunLog) -> StopRequested | None:
        """Let other threads write to ``log``; returns a stop that arrived before, for the caller to log."""
        with self._lock:
            self._log = log
            self._phase = "between"
            pending, self._pending = self._pending, None
            return pending

    def close(self) -> None:
        """No stop and no write from another thread after this."""
        with self._lock:
            self._phase = "ending"
            self._log = None

    def set_phase(self, phase: Phase) -> None:
        with self._lock:
            self._phase = phase

    @contextmanager
    def in_phase(self, phase: Phase) -> Iterator[None]:
        """Set ``phase`` for the block and ``between`` on exit, also when it raises."""
        self.set_phase(phase)
        try:
            yield
        finally:
            self.set_phase("between")
