"""The service process (services/robot/docs/service.md#robot-service): the lock, the backend, the socket and the way
out."""

from __future__ import annotations

import os
import signal
import sys
import threading
import traceback
from multiprocessing.connection import Listener
from types import FrameType
from typing import NoReturn

from contract import backend, process, wire
from contract.env import ROBOT_SOCKET, robot_lock_path
from services.robot import backends, lock, protocol
from services.robot.service import server
from services.robot.service.motion import Motion
from services.robot.state_store import StateStore

SOCKET_MODE = 0o600
EXIT_CONFIG_ERROR = 2
EXIT_STARTUP_FAILED = 4  # the backend could not be made ready (EXIT_LOCKED is 3)


def start_motion(robot: backends.RobotBackend, store: StateStore) -> Motion:
    """The service's one sport client, motion clock and arm hook, from the backend, in a started Motion."""
    client, wait, arm_hook = robot.motion(store)
    motion = Motion(client, wait, store, arm_hook)
    motion.start()
    return motion


def _on_sigterm(signum: int, frame: FrameType | None) -> NoReturn:
    raise SystemExit(0)


def _fail(text: str, code: int) -> NoReturn:
    print(f"robot service: {text}", file=sys.stderr)
    sys.exit(code)


def main() -> None:
    process.capture_stdout()
    path = os.environ.get(ROBOT_SOCKET, "")
    if not path:
        _fail(f"{ROBOT_SOCKET} is not set", EXIT_CONFIG_ERROR)
    try:
        robot = backends.load()
    except backend.BackendNotConfigured as e:
        _fail(str(e), EXIT_CONFIG_ERROR)
    lock_path = robot_lock_path(path)
    if not lock.acquire(lock_path):
        _fail(f"another robot service holds {lock_path}", protocol.EXIT_LOCKED)
    try:
        store, _source = robot.start_source()
        motion = start_motion(robot, store)
    except backend.BackendNotConfigured as e:
        _fail(str(e), EXIT_CONFIG_ERROR)
    except backends.StartupFailed as e:
        _fail(str(e), EXIT_STARTUP_FAILED)
    process.start_orphan_watchdog(on_orphan=lambda: motion.lease.halt("dispatcher gone"))
    if os.path.exists(path):  # left by a service that was killed; the lock says none is running
        os.unlink(path)
    signal.signal(signal.SIGTERM, _on_sigterm)
    try:
        with Listener(path, family=wire.FAMILY) as listener:  # closing it removes the socket file
            os.chmod(path, SOCKET_MODE)
            process.write_raw_stdout(protocol.READY_LINE + "\n")
            print(f"robot service: {robot.name} ready on {path}", file=sys.stderr, flush=True)
            while True:
                try:
                    conn = listener.accept()
                except OSError:
                    traceback.print_exc(file=sys.stderr)
                    continue
                args = (conn, store, robot.name, motion)
                threading.Thread(target=server.serve, args=args, name="robot-conn", daemon=True).start()
    finally:
        motion.lease.shutdown()
        try:
            robot.restore_remote_command()
        except Exception:
            traceback.print_exc(file=sys.stderr)


if __name__ == "__main__":
    main()
