"""``go2 bot`` Telegram transport (docs/running.md): long polling, HTML replies."""

from __future__ import annotations

import argparse
import asyncio
import atexit
import functools
import os
import signal
import sys
import traceback
from collections.abc import Awaitable, Callable, Coroutine
from pathlib import Path
from typing import Any

from telegram import Update
from telegram.constants import ParseMode
from telegram.ext import (
    Application,
    ApplicationBuilder,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from ..app import STOP_MOVE_TIMEOUT_S, build_dispatcher
from ..config import TOKEN_ENV, Config, load_config_and_env
from ..dispatcher import Dispatcher
from ..models import BusyError, StartupError
from ..registry import Registry
from . import startup_error_text, texts
from .telegram_progress import Edit, TelegramProgress
from .telegram_text import format_outcome, h

__all__ = [
    "build_application",
    "on_start",
    "on_stop",
    "on_text",
    "on_post_init",
    "on_post_stop",
    "on_stop_signal",
    "main",
    "TOKEN_ENV",
    "SOURCE",
    "STOP_WORD",
    "SHUTDOWN_EXTRA_S",
    "STOP_SIGNALS",
    "SHUTDOWN_SOURCE",
]

SOURCE = "telegram"
STOP_WORD = "stop"  # matched after strip().lower() (docs/safety.md)
SHUTDOWN_EXTRA_S = 5.0  # post_stop waits the STOP_MOVE policy timeout + this (docs/running.md)
SHUTDOWN_SOURCE = "shutdown"  # request_stop source on SIGINT/SIGTERM (as shutdown())
STOP_SIGNALS = (signal.SIGINT, signal.SIGTERM)
_STOPPING_KEY = "stop_signal_received"
MISSING_TOKEN = f"Missing {TOKEN_ENV}."
NO_ALLOWED_USERS_WARNING = "Warning: telegram.allowed_user_ids is empty; the bot will answer nobody."
UNAUTHORISED_WARNING = "Warning: ignoring Telegram message from unauthorised user {user_id}."
IDLE_STOP_FAILED = "Warning: the StopMove for a stop with no task failed: {result}"

Handler = Callable[[Update, ContextTypes.DEFAULT_TYPE], Coroutine[Any, Any, None]]


def _dispatcher(context: Any) -> Dispatcher:
    return context.application.bot_data["dispatcher"]


def _cfg(context: Any) -> Config:
    return context.application.bot_data["cfg"]


def _progress(context: Any) -> TelegramProgress | None:
    return context.application.bot_data.get("progress")


async def _reply(message: Any, text: str) -> Any:
    return await message.reply_text(text, parse_mode=ParseMode.HTML)


def _editor(sent: Any) -> Edit:
    return functools.partial(sent.edit_text, parse_mode=ParseMode.HTML)


def _guarded(fn: Callable[[Any, Any, Any], Awaitable[None]]) -> Handler:
    """Missing user/message → ignore; unauthorised → no reply, stderr warning;
    any exception → traceback on stderr and the ``ERROR_REPLY`` category, never the detail."""

    @functools.wraps(fn)
    async def handler(update: Any, context: Any) -> None:
        user = update.effective_user
        message = update.effective_message
        if user is None or message is None:
            return
        if user.id not in _cfg(context).telegram.allowed_user_ids:
            print(UNAUTHORISED_WARNING.format(user_id=user.id), file=sys.stderr, flush=True)
            return
        try:
            await fn(user, message, context)
        except Exception:  # noqa: BLE001 - reported to the operator
            traceback.print_exc(file=sys.stderr)
            await _reply(message, texts.ERROR_REPLY)

    return handler


async def _stop(message: Any, context: Any) -> None:
    dispatcher = _dispatcher(context)
    if dispatcher.request_stop(SOURCE) == "stopping":
        await _reply(message, texts.STOPPING)
        return
    result = await asyncio.to_thread(dispatcher.stop_robot)  # off the event loop: the fallback takes seconds
    if result is None:  # an earlier stop is still being sent; its reply carries the result
        await _reply(message, texts.STOPPING)
        return
    if not result.ok:  # no task, so no run log to hold it
        print(IDLE_STOP_FAILED.format(result=result.model_dump_json(exclude_none=True)), file=sys.stderr, flush=True)
    await _reply(message, texts.IDLE_STOP_SENT if result.ok else texts.TELEGRAM_STOP_MOVE_WARNING)


@_guarded
async def on_start(user: Any, message: Any, context: Any) -> None:
    await _reply(message, h(texts.help_text(_cfg(context).robot.backend)))


@_guarded
async def on_stop(user: Any, message: Any, context: Any) -> None:
    await _stop(message, context)


@_guarded
async def on_text(user: Any, message: Any, context: Any) -> None:
    text = (message.text or "").strip()
    if text.lower() == STOP_WORD:
        await _stop(message, context)
        return
    if not text:
        await _reply(message, texts.EMPTY_TASK)
        return
    dispatcher = _dispatcher(context)
    if dispatcher.is_busy():
        await _reply(message, texts.BUSY)
        return
    working = await _reply(message, texts.WORKING)  # the first progress message, edited in place (docs/running.md)
    progress = _progress(context)

    async def new_message(text: str) -> Edit:  # the progress message of a later model call
        return _editor(await _reply(message, text))

    if progress is not None and not progress.open(_editor(working), new_message):
        await _reply(message, texts.BUSY)  # another handler started a task during the await
        return
    try:
        outcome = await asyncio.to_thread(dispatcher.run_task, text, source=SOURCE, sender_id=str(user.id))
    except BusyError:
        await _reply(message, texts.BUSY)
        return
    finally:
        if progress is not None:
            await progress.close()
    await _reply(message, format_outcome(outcome, dispatcher.registry))


def on_stop_signal(app: Application) -> None:
    """SIGINT/SIGTERM: stop the running task *first*, then end ``run_polling``.

    PTB's ``Application.stop()`` waits for every in-flight handler (including a running
    ``run_task``) before ``post_stop`` runs, so the kill must happen here, not only in
    ``on_post_stop``. ``request_stop`` is non-blocking: it kills the current skill; the
    executor then sends StopMove and the task ends ``STOPPED`` (docs/safety.md, dispatcher/docs/loop-and-context.md)."""
    app.bot_data["dispatcher"].request_stop(SHUTDOWN_SOURCE)
    if not app.bot_data.get(_STOPPING_KEY):
        app.bot_data[_STOPPING_KEY] = True
        app.stop_running()


async def on_post_init(app: Application) -> None:
    """Replace PTB's stop-signal handlers (which only raise ``SystemExit``) with
    ``on_stop_signal``. Runs inside ``run_polling`` after PTB installed its own."""
    loop = asyncio.get_running_loop()
    for sig in STOP_SIGNALS:
        loop.add_signal_handler(sig, on_stop_signal, app)


async def on_post_stop(app: Application) -> None:
    """Backstop (docs/running.md): waits for / force-ends a task still running."""
    dispatcher: Dispatcher = app.bot_data["dispatcher"]
    await asyncio.to_thread(dispatcher.shutdown, STOP_MOVE_TIMEOUT_S + SHUTDOWN_EXTRA_S)


def build_application(
    dispatcher: Dispatcher, cfg: Config, token: str, progress: TelegramProgress | None = None
) -> Application:
    """``progress`` must be ``dispatcher``'s observer; without it the bot shows no live progress."""
    app = (
        ApplicationBuilder()
        .token(token)
        .concurrent_updates(True)  # REQUIRED: otherwise "stop" cannot arrive during a task
        .post_init(on_post_init)  # stop the task on SIGINT/SIGTERM first
        .post_stop(on_post_stop)
        .build()
    )
    msg = filters.UpdateType.MESSAGE  # new messages only; ignore edited messages
    app.add_handler(CommandHandler("start", on_start, filters=msg))
    app.add_handler(CommandHandler("stop", on_stop, filters=msg))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND & msg, on_text))
    app.bot_data["dispatcher"] = dispatcher
    app.bot_data["cfg"] = cfg
    app.bot_data["progress"] = progress
    return app


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="go2 bot", description="Go2 LLM dispatcher Telegram bot.")
    p.add_argument("--config", type=Path, default=None, help="config file (default ./config.toml)")
    return p


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        return _serve(args.config)
    except StartupError as e:
        print(startup_error_text(e), file=sys.stderr)
        return 2


def _serve(config_path: Path | None) -> int:
    cfg = load_config_and_env(config_path, {})
    token = os.environ.get(TOKEN_ENV, "").strip()
    if not token:
        print(MISSING_TOKEN, file=sys.stderr)
        return 2
    if not cfg.telegram.allowed_user_ids:
        print(NO_ALLOWED_USERS_WARNING, file=sys.stderr)
    progress: TelegramProgress | None = None

    def make_progress(registry: Registry) -> TelegramProgress:
        nonlocal progress  # the bot keeps the observer it gives the dispatcher
        progress = TelegramProgress(registry)
        return progress

    dispatcher = build_dispatcher(cfg, reset_stub=True, observer=make_progress)
    atexit.register(dispatcher.shutdown, 0)
    build_application(dispatcher, cfg, token, progress).run_polling()
    return 0


if __name__ == "__main__":
    sys.exit(main())
