"""AnthropicPlanner over httpx.MockTransport — no network (dispatcher/docs/llm.md, tests/docs/testing.md)."""

from __future__ import annotations

import json
import threading

import httpx2 as httpx  # the SDK's HTTP library (see llm/anthropic_planner.py)
import pytest

from dispatcher import prompts
from dispatcher.llm.anthropic_planner import AnthropicPlanner
from dispatcher.llm.client import InfraRetry, LLMInterrupted, LLMResult, LLMUnavailable
from dispatcher.llm.surface import PromptSurface
from dispatcher.models import ToolCall
from dispatcher.planning.schema import TOOL_NAME, plan_tool_schema
from dispatcher.planning.validation import PlanCheck, check_reply
from dispatcher.registry import Registry
from dispatcher.tests.helpers import make_config

H = 5
SYSTEM = ("system one", "## Skills\ncatalog")
SCHEMA = plan_tool_schema(H, watched=["turn", "walk"], wakeable=["wait"])
SURFACE = PromptSurface(
    system=SYSTEM, catalog_text="catalog", tool_schema=SCHEMA, registry_hash="0" * 16, skills=("sit",)
)
USER = "## Task\nsit down"
USAGE = {"input_tokens": 321, "output_tokens": 45}
GOOD_INPUT = {"status": "PLAN", "steps": [{"skill": "sit", "params": {}}]}


def check(r: LLMResult) -> PlanCheck:
    """The reply check the loop runs on every planner reply (dispatcher/docs/llm.md)."""
    return check_reply(r.tool_calls, cut_off=r.cut_off, horizon=H, registry=Registry({}))


def message(content, stop_reason="tool_use", usage=USAGE):
    return {
        "id": "msg_01",
        "type": "message",
        "role": "assistant",
        "model": "m",
        "content": content,
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": usage,
    }


def tool_use(inp, name=TOOL_NAME, id_="toolu_1"):
    return {"type": "tool_use", "id": id_, "name": name, "input": inp}


def ok(body=None):
    return httpx.Response(200, json=body or message([tool_use(GOOD_INPUT)]), headers={"request-id": "req_123"})


class Harness:
    """Scripted HTTP replies, recorded requests, sleeps and infra-retry callbacks."""

    def __init__(self, tmp_path, replies, *, wait_result=False, llm=None):
        self.replies = list(replies)
        self.requests: list[httpx.Request] = []
        self.sleeps: list[float] = []
        self.retries: list[InfraRetry] = []
        self.stop_event = threading.Event()
        self.wait_result = wait_result
        cfg = make_config(tmp_path, llm=llm or {})
        transport = httpx.MockTransport(self._handle)
        self.planner = AnthropicPlanner(
            "test-key", cfg.llm, SURFACE, http_client=httpx.Client(transport=transport), wait=self._wait
        )

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        assert self.replies, "more requests than scripted replies"
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    def _wait(self, ev, s):
        self.sleeps.append(s)
        return self.wait_result

    def plan(self, remaining=1000.0):
        return self.planner.plan(
            user=USER,
            call_index=7,
            remaining_s=lambda: remaining,
            stop_event=self.stop_event,
            on_infra_retry=self.retries.append,
        )


def test_request_body(tmp_path):
    h = Harness(tmp_path, [ok()])
    h.plan()
    assert len(h.requests) == 1
    req = h.requests[0]
    assert req.url.path == "/v1/messages"
    body = json.loads(req.content)
    assert body["tool_choice"] == {"type": "auto"}
    assert body["thinking"] == {"type": "between_tools"}
    assert body["system"] == [
        {"type": "text", "text": SYSTEM[0]},
        {"type": "text", "text": SYSTEM[1], "cache_control": {"type": "ephemeral"}},
    ]
    assert req.content.count(b'"cache_control"') == 1  # the only breakpoint (dispatcher/docs/llm.md)
    assert body["messages"] == [{"role": "user", "content": USER}]
    assert body["tools"] == [SCHEMA]
    assert "strict" not in json.dumps(body)
    assert not body.get("stream")
    assert "temperature" not in json.dumps(body) and "extra_body" not in body
    cfg = make_config(tmp_path).llm  # the defaults (dispatcher/docs/llm.md)
    assert body["model"] == cfg.model == "claude-sonnet-5-5"
    assert body["max_tokens"] == cfg.max_tokens == 8192


def test_request_thinking_adaptive(tmp_path):
    h = Harness(tmp_path, [ok()], llm={"thinking": "adaptive"})
    h.plan()
    assert json.loads(h.requests[0].content)["thinking"] == {"type": "adaptive"}


def test_valid_tool_use_parsed(tmp_path):
    h = Harness(tmp_path, [ok()])
    r = h.plan()
    assert r.tool_calls == [ToolCall(name=TOOL_NAME, input=GOOD_INPUT)]
    c = check(r)
    assert c.errors == [] and c.rejection_kind == "none"
    assert c.plan is not None and c.plan.steps[0].skill == "sit"
    assert {k: r.usage[k] for k in USAGE} == USAGE
    assert r.attempts == 1
    assert r.stop_reason == "tool_use"
    assert r.response_id == "msg_01" and r.request_id == "req_123"
    assert r.content == [
        {
            "type": "tool_use",
            "id": "toolu_1",
            "name": TOOL_NAME,
            "input": GOOD_INPUT,
            **{k: v for k, v in r.content[0].items() if k not in ("type", "id", "name", "input")},
        }
    ]
    assert r.latency_ms >= 0 and r.total_ms >= r.latency_ms
    assert h.retries == [] and h.sleeps == []


def test_every_tool_use_block_kept_in_order(tmp_path):
    second = {"status": "DONE", "steps": [], "message": "x"}
    thinking = {"type": "thinking", "thinking": "", "signature": "sig"}
    text = {"type": "text", "text": "thinking aloud"}
    body = message([thinking, text, tool_use(GOOD_INPUT), tool_use(second, id_="toolu_2")])
    r = Harness(tmp_path, [ok(body)]).plan()
    assert r.tool_calls == [ToolCall(name=TOOL_NAME, input=GOOD_INPUT), ToolCall(name=TOOL_NAME, input=second)]
    assert [b["type"] for b in r.content] == ["thinking", "text", "tool_use", "tool_use"]
    c = check(r)  # the first submit_plan ends the sequence; the second is dropped
    assert c.plan is not None and [d.reason for d in c.dropped] == ["after_submit_plan"]


def test_invalid_tool_input_validated(tmp_path):
    body = message([tool_use({"status": "PLAN", "steps": [{"skill": "sit"}] * (H + 1)})])
    c = check(Harness(tmp_path, [ok(body)]).plan())
    assert c.plan is None and c.rejection_kind == "horizon"
    assert c.errors == [f"plan has {H + 1} steps; the maximum is {H}"]


def test_text_only_reply_is_no_tool_call(tmp_path):
    body = message([{"type": "text", "text": "I would sit down."}], stop_reason="end_turn")
    r = Harness(tmp_path, [ok(body)]).plan()
    assert r.tool_calls == [] and r.content[0]["type"] == "text"
    c = check(r)
    assert c.plan is None and c.rejection_kind == "no_tool_call" and c.errors == [prompts.ERR_NO_TOOL_CALL]


def test_max_tokens(tmp_path):
    body = message([tool_use({"status": "PLAN"})], stop_reason="max_tokens")
    r = Harness(tmp_path, [ok(body)]).plan()
    assert r.stop_reason == "max_tokens" and r.tool_calls == [ToolCall(name=TOOL_NAME, input={"status": "PLAN"})]
    c = check(r)
    assert c.plan is None and c.rejection_kind == "max_tokens" and c.errors == [prompts.ERR_MAX_TOKENS]


def test_529_then_200(tmp_path):
    h = Harness(tmp_path, [httpx.Response(529, json={"type": "error"}), ok()])
    r = h.plan()
    assert r.attempts == 2 and r.tool_calls == [ToolCall(name=TOOL_NAME, input=GOOD_INPUT)]
    assert h.sleeps == [1.0]
    assert len(h.retries) == 1
    rec = h.retries[0]
    assert rec.call_index == 7 and rec.attempt == 1
    assert rec.status_code == 529 and rec.sleep_s == 1.0


def test_429_retry_after(tmp_path):
    h = Harness(tmp_path, [httpx.Response(429, json={}, headers={"retry-after": "2"}), ok()])
    h.plan()
    assert h.sleeps == [2.0]


def test_retry_after_capped(tmp_path):
    h = Harness(tmp_path, [httpx.Response(429, json={}, headers={"retry-after": "120"}), ok()])
    h.plan()
    assert h.sleeps == [30.0]


@pytest.mark.parametrize("value", ["soon", "-1"], ids=["non_numeric", "negative"])
def test_bad_retry_after_ignored(tmp_path, value):
    h = Harness(tmp_path, [httpx.Response(429, json={}, headers={"retry-after": value}), ok()])
    h.plan()
    assert h.sleeps == [1.0]  # the first backoff


@pytest.mark.parametrize("status, retried", [(408, True), (409, True), (404, False)])
def test_4xx_retry_classification(tmp_path, status, retried):
    h = Harness(tmp_path, [httpx.Response(status, json={}), ok()])
    if retried:
        assert h.plan().attempts == 2
    else:
        with pytest.raises(LLMUnavailable):
            h.plan()
        assert len(h.requests) == 1


def test_500_three_times_unavailable(tmp_path):
    h = Harness(tmp_path, [httpx.Response(500, json={})] * 3)
    with pytest.raises(LLMUnavailable) as ei:
        h.plan()
    assert len(h.requests) == 3 and h.sleeps == [1.0, 4.0] and len(h.retries) == 2
    assert ei.value.detail == "InternalServerError 500"


def test_connection_error_retried(tmp_path):
    h = Harness(tmp_path, [httpx.ConnectError("boom"), ok()])
    r = h.plan()
    assert r.attempts == 2 and len(h.requests) == 2
    assert h.retries[0].error_type == "APIConnectionError"
    assert h.retries[0].status_code is None


def test_connection_errors_exhausted(tmp_path):
    h = Harness(tmp_path, [httpx.ConnectError("boom")] * 3)
    with pytest.raises(LLMUnavailable) as ei:
        h.plan()
    assert ei.value.detail == "APIConnectionError"


def test_wait_true_is_operator_interrupt(tmp_path):
    h = Harness(tmp_path, [httpx.Response(529, json={}), ok()], wait_result=True)
    with pytest.raises(LLMInterrupted) as ei:
        h.plan()
    assert ei.value.cause == "operator" and len(h.requests) == 1


def test_remaining_zero_no_request(tmp_path):
    h = Harness(tmp_path, [ok()])
    with pytest.raises(LLMInterrupted) as ei:
        h.plan(remaining=0.0)
    assert ei.value.cause == "task_time_limit" and h.requests == []


def test_stop_set_before_attempt(tmp_path):
    h = Harness(tmp_path, [ok()])
    h.stop_event.set()
    with pytest.raises(LLMInterrupted) as ei:
        h.plan()
    assert ei.value.cause == "operator" and h.requests == []


def test_backoff_longer_than_remaining(tmp_path):
    h = Harness(tmp_path, [httpx.Response(529, json={}), ok()])
    with pytest.raises(LLMInterrupted) as ei:
        h.plan(remaining=1.0)  # sleep 1.0 >= remaining 1.0
    assert ei.value.cause == "task_time_limit" and h.retries == [] and h.sleeps == []


def test_zero_infra_retries(tmp_path):
    h = Harness(tmp_path, [httpx.Response(503, json={})], llm={"infra_backoff_s": []})
    with pytest.raises(LLMUnavailable):
        h.plan()
    assert len(h.requests) == 1
