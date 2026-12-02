"""``go2`` command line (docs/running.md)."""

from __future__ import annotations

import argparse
import atexit
import dataclasses
import json
import signal
import sys
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

from analysis import report

from .. import app
from ..config import load_config_and_env
from ..dispatcher import Dispatcher
from ..models import ConfigError, StartupError, TaskOutcome
from . import startup_error_text, texts
from .console_trace import ConsoleTrace

SOURCE = "cli"
JOIN_POLL_S = 0.2  # main thread join period, so signals are handled (docs/running.md)
EXIT_OK = 0
EXIT_FAIL = 1
EXIT_USAGE = 2
EXIT_SIGINT = 130
EXIT_SIGTERM = 143
TOOL_SCHEMA_HEADER = "## Tool schema"
REGISTRY_HASH_LINE = "Registry hash: {hash}"


# --- arguments -------------------------------------------------------------------------


def _bound(text: str, *, end_of_day: bool) -> datetime:
    try:
        return report.parse_bound(text, end_of_day=end_of_day)
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected YYYY-MM-DD or YYYY-MM-DDTHH:MM, got {text!r}") from None


def _since(text: str) -> datetime:
    return _bound(text, end_of_day=False)


def _until(text: str) -> datetime:
    return _bound(text, end_of_day=True)


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="go2", description="Go2 LLM dispatcher command line.")
    p.add_argument("--config", type=Path, default=None, help="config file (default ./config.toml)")
    p.add_argument("--backend", choices=("stub", "real"), help="override robot.backend")
    p.add_argument("--horizon", type=int, help="override loop.planning_horizon")
    p.add_argument(
        "--fault",
        action="append",
        metavar="STEP:KIND",
        help="inject a stub fault at dispatched step STEP (repeatable; replaces stub.faults)",
    )
    p.add_argument("--room", metavar="NAME", help="use the stub room NAME (overrides stub.room, replaces stub.objects)")
    p.add_argument(
        "--reset-stub", action="store_true", help="reset the stub state file to stub.initial_posture and exit"
    )
    sub = p.add_subparsers(dest="command", metavar="COMMAND")
    run = sub.add_parser("run", help="run one task")
    run.add_argument("task", metavar="TASK")
    sub.add_parser("catalog", help="print system text, catalog, tool schema and registry hash")
    sub.add_parser("state", help="read the robot state and print it as JSON")
    sub.add_parser("fetch-weights", help="download the robot.yolo_weights file if missing (needs the vision extra)")
    rep = sub.add_parser("report", help="print a latency report from existing run logs")
    rep.add_argument("folder", type=Path, nargs="?", metavar="FOLDER", help="log folder (default: the study folder)")
    rep.add_argument("--since", type=_since, metavar="WHEN", help="first task start, YYYY-MM-DD[THH:MM], local time")
    rep.add_argument("--until", type=_until, metavar="WHEN", help="last task start; a bare date covers the whole day")
    rep.add_argument("--model", metavar="NAME", help="only tasks of this model, the exact index.jsonl model string")
    bot = sub.add_parser("bot", add_help=False, help="run the Telegram bot (go2 bot [--config PATH]; docs/running.md)")
    bot.add_argument("bot_args", nargs=argparse.REMAINDER)
    return p


def _parse_fault(text: str) -> dict[str, Any]:
    step, sep, kind = text.partition(":")
    try:
        if not sep:
            raise ValueError
        return {"step": int(step), "kind": kind}
    except ValueError:
        raise ConfigError(f"--fault must be STEP:KIND, got {text!r}") from None


def _overrides(args: argparse.Namespace) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if args.backend is not None:
        out["robot.backend"] = args.backend
    if args.horizon is not None:
        out["loop.planning_horizon"] = args.horizon
    if args.fault:
        out["stub.faults"] = [_parse_fault(f) for f in args.fault]
    if args.room:  # an empty name is no override (docs/configuration.md)
        out["stub.room"] = args.room
        out["stub.objects"] = {}  # the flag replaces the config's world (docs/configuration.md)
    return out


# --- commands without a dispatcher ------------------------------------------------------


def cmd_catalog(cfg) -> int:
    surface = app.load_prompt_surface(cfg)
    print(surface.system[0])
    print()
    print(surface.system[1])
    print()
    print(TOOL_SCHEMA_HEADER)
    print(json.dumps(surface.tool_schema, indent=2))
    print()
    print(REGISTRY_HASH_LINE.format(hash=surface.registry_hash))
    return EXIT_OK


def cmd_state(cfg) -> int:
    state = app.read_robot_state(cfg)
    if state is None:
        print("Robot state unavailable.", file=sys.stderr)
        return EXIT_FAIL
    print(json.dumps(dataclasses.asdict(state), indent=2))
    return EXIT_OK


def cmd_fetch_weights(cfg) -> int:
    try:
        return app.fetch_weights(cfg)  # the downloader prints its own status and errors
    except KeyboardInterrupt:
        return EXIT_SIGINT


def cmd_reset_stub(cfg) -> int:
    if cfg.robot.backend != "stub":
        print('--reset-stub needs robot.backend = "stub".', file=sys.stderr)
        return EXIT_USAGE
    app.reset_stub(cfg)
    print(f"Stub reset: {cfg.stub.initial_posture} ({cfg.stub.state_file}).")
    return EXIT_OK


def cmd_report(args: argparse.Namespace) -> int:
    # An explicit folder needs no config, so a report never depends on the current config (analysis/docs/report.md).
    folder = args.folder
    if folder is None:
        folder = load_config_and_env(args.config, _overrides(args)).log.dir / report.STUDY_FOLDER
    try:
        print(report.render(report.build(folder, args.since, args.until, args.model)))
    except report.NoLogs as e:
        print(e, file=sys.stderr)
        return EXIT_FAIL
    return EXIT_OK


# --- running tasks ----------------------------------------------------------------------


class _Runner:
    """Runs tasks in a worker thread; the main thread waits and handles signals."""

    def __init__(self, dispatcher: Dispatcher):
        self.d = dispatcher
        self.stop_requested = False

    def install(self) -> None:
        atexit.register(self.d.shutdown, 0)
        signal.signal(signal.SIGINT, self._on_sigint)
        signal.signal(signal.SIGTERM, self._on_sigterm)

    def _hard_exit(self, code: int) -> None:
        atexit.unregister(self.d.shutdown)
        self.d.shutdown(0)
        raise SystemExit(code)

    def _on_sigint(self, signum, frame) -> None:
        if not self.stop_requested and self.d.is_busy():
            self.stop_requested = True
            self.d.request_stop(SOURCE)
            print(texts.STOPPING, flush=True)
            return
        self._hard_exit(EXIT_SIGINT)

    def _on_sigterm(self, signum, frame) -> None:
        self._hard_exit(EXIT_SIGTERM)

    def run(self, task: str) -> TaskOutcome:
        box: dict[str, Any] = {}

        def work() -> None:
            try:
                box["outcome"] = self.d.run_task(task, source=SOURCE)
            except BaseException as e:  # noqa: BLE001 - re-raised in the main thread
                box["error"] = e

        t = threading.Thread(target=work, name="go2-task", daemon=True)
        t.start()
        while t.is_alive():
            t.join(JOIN_POLL_S)
        if "error" in box:
            raise box["error"]
        return box["outcome"]


def cmd_run(cfg, task: str) -> int:
    if not task.strip():
        print(texts.EMPTY_TASK, file=sys.stderr)
        return EXIT_USAGE
    d = app.build_dispatcher(cfg, reset_stub=True, observer=ConsoleTrace)
    runner = _Runner(d)
    runner.install()
    outcome = runner.run(task)  # the ConsoleTrace is the only output (docs/running.md)
    return EXIT_OK if outcome.outcome == "DONE" else EXIT_FAIL


# --- entry point ------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["bot"]:
        from . import telegram_bot  # lazy: keeps the Telegram library out of other commands

        return telegram_bot.main(argv[1:])
    parser = _parser()
    args = parser.parse_args(argv)
    if args.command == "bot":
        parser.error("bot takes no global options: go2 bot [--config PATH]")
    if args.reset_stub and args.command is not None:
        parser.error("--reset-stub takes no command")
    if not args.reset_stub and args.command is None:
        parser.error("a command is required (run, catalog, state, fetch-weights, report) or --reset-stub")
    try:
        return _run_command(args)
    except StartupError as e:
        print(startup_error_text(e), file=sys.stderr)
        return EXIT_USAGE


def _run_command(args: argparse.Namespace) -> int:
    if args.command == "report":
        return cmd_report(args)
    cfg = load_config_and_env(args.config, _overrides(args))
    if args.reset_stub:
        return cmd_reset_stub(cfg)
    if args.command == "catalog":
        return cmd_catalog(cfg)
    if args.command == "state":
        return cmd_state(cfg)
    if args.command == "fetch-weights":
        return cmd_fetch_weights(cfg)
    return cmd_run(cfg, args.task)


if __name__ == "__main__":
    sys.exit(main())
