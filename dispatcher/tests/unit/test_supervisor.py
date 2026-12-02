"""ServiceSupervisor.stop: SIGTERM, then SIGKILL after the grace period (docs/running.md)."""

from __future__ import annotations

import io
import subprocess

from dispatcher.execution.supervisor import ServiceSpec, ServiceSupervisor


class _FakeProc:
    """A Popen stand-in that exits on SIGTERM unless ``hangs``; records the signals and wait timeouts."""

    def __init__(self, *, hangs: bool):
        self.hangs = hangs
        self.pid = 4242
        self.returncode: int | None = None
        self.stdout = io.StringIO()
        self.calls: list[str] = []
        self.waits: list[float | None] = []

    def poll(self) -> int | None:
        return self.returncode

    def terminate(self) -> None:
        self.calls.append("terminate")
        if not self.hangs:
            self.returncode = -15

    def kill(self) -> None:
        self.calls.append("kill")
        self.returncode = -9

    def wait(self, timeout: float | None = None) -> int:
        self.waits.append(timeout)
        if self.returncode is None:
            raise subprocess.TimeoutExpired("svc", timeout or 0.0)
        return self.returncode


class _Supervisor(ServiceSupervisor):
    def start(self) -> None:
        raise AssertionError("not used")


def _stop(tmp_path, proc: _FakeProc) -> str:
    spec = ServiceSpec(name="test service", module="svc", ready_line="ready", startup_timeout_s=1.0, stop_grace_s=2.5)
    sup = _Supervisor(spec, tmp_path, tmp_path / "svc.log", env=dict)
    sup._proc = proc  # type: ignore[assignment]
    sup.stop()
    sup.stop()  # idempotent
    assert sup.pid is None and proc.stdout.closed
    return (tmp_path / "svc.log").read_text(encoding="utf-8")


def test_stop_within_grace_does_not_kill(tmp_path):
    proc = _FakeProc(hangs=False)
    log = _stop(tmp_path, proc)
    assert proc.calls == ["terminate"] and proc.waits == [2.5]
    assert "killed" not in log and "test service stopped (exit code -15)" in log


def test_stop_kills_after_grace(tmp_path):
    proc = _FakeProc(hangs=True)
    log = _stop(tmp_path, proc)
    assert proc.calls == ["terminate", "kill"] and proc.waits == [2.5, None]
    assert "test service killed after 2.5s grace" in log and "test service stopped (exit code -9)" in log
