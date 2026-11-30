"""ScriptedPlanner: a PlannerClient that replays scripted replies (tests/docs/testing.md)."""

from __future__ import annotations

import threading
from collections.abc import Callable, Sequence
from typing import Any

from dispatcher.llm.client import InfraRetry, LLMResult
from dispatcher.llm.surface import PromptSurface
from dispatcher.models import ToolCall
from dispatcher.planning.plan import Plan
from dispatcher.planning.schema import TOOL_NAME

SCRIPTED_USAGE = {"input_tokens": 100, "output_tokens": 20}


class ScriptedPlanner:
    """Returns ``items`` in order, one per ``plan()`` call:

    - a ``Plan`` -> its dump as raw tool input (the loop re-validates it);
    - a ``dict`` -> raw tool input (the loop validates it);
    - a ``list`` of ``ToolCall`` -> those tool calls, in order, whatever their names;
    - an exception instance -> raised.

    ``surface`` is the fixed request part it reports (it sends nothing).
    ``calls`` records every call's kwargs. ``on_call(call_index)`` runs before returning
    or raising. Calling more times than scripted raises ``AssertionError``.
    """

    def __init__(
        self,
        items: Sequence[Plan | dict | list[ToolCall] | BaseException],
        surface: PromptSurface,
        on_call: Callable[[int], None] | None = None,
    ):
        self.items = list(items)
        self.surface = surface
        self.on_call = on_call
        self.calls: list[dict[str, Any]] = []

    @property
    def remaining(self) -> int:
        return len(self.items) - len(self.calls)

    def plan(
        self,
        *,
        user: str,
        call_index: int,
        remaining_s: Callable[[], float],
        stop_event: threading.Event,
        on_infra_retry: Callable[[InfraRetry], None],
    ) -> LLMResult:
        kwargs = {
            "user": user,
            "call_index": call_index,
            "remaining_s": remaining_s,
            "stop_event": stop_event,
            "on_infra_retry": on_infra_retry,
        }
        n = len(self.calls)
        self.calls.append(kwargs)
        if n >= len(self.items):
            raise AssertionError(f"ScriptedPlanner called {n + 1} times; only {len(self.items)} replies scripted")
        item = self.items[n]
        if self.on_call is not None:
            self.on_call(call_index)
        if isinstance(item, BaseException):
            raise item
        if isinstance(item, Plan):
            calls = [ToolCall(name=TOOL_NAME, input=item.model_dump(exclude_none=True))]
        elif isinstance(item, dict):
            calls = [ToolCall(name=TOOL_NAME, input=item)]
        elif isinstance(item, list):
            calls = item
        else:
            raise TypeError(f"unsupported scripted item: {item!r}")
        return LLMResult(
            tool_calls=calls,
            usage=dict(SCRIPTED_USAGE),
            stop_reason="tool_use",
            content=[
                {"type": "tool_use", "id": f"toolu_scripted_{n + 1}_{i}", "name": c.name, "input": c.input}
                for i, c in enumerate(calls, start=1)
            ],
            latency_ms=0.0,
            total_ms=0.0,
            attempts=1,
            response_id=f"msg_scripted_{n + 1}",
            request_id=None,
        )
