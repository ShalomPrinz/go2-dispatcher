# The LLM layer

How the dispatcher calls the planner model: provider and model, the exact request, how a reply is turned into a plan or rejected, schema retry, horizon rejection, and infrastructure retries. What the model must return and what it sees are in [loop-and-context.md](loop-and-context.md). Code: the `dispatcher/llm/` package: `client.py` (the `PlannerClient` protocol, `LLMResult`, `CUT_OFF_STOP_REASONS`, and the `LLMUnavailable` and `LLMInterrupted` errors), `retry.py` (the infrastructure-retry loop shared by the providers), `anthropic_planner.py` (`AnthropicPlanner`), `openrouter_planner.py` (`OpenRouterPlanner`, `OpenRouterError`) and `surface.py` (`PromptSurface`, built by `context.build_prompt_surface`); the plan contract it carries (tool schema, validation) is in `dispatcher/planning/` ([loop-and-context.md](loop-and-context.md#design-decisions)); config keys under `[llm]` in [configuration.md](../../docs/configuration.md).

## Provider and model

- **Provider:** `llm.provider` selects one of two (default `anthropic`; the provider is logged in `task_start.config` and every `index.jsonl` row):
  - `anthropic`: the Anthropic Messages API, through the official `anthropic` Python SDK (1.x, which runs on `httpx2`). This is the study's planner; research data comes from it only ([run-log.md](run-log.md#files)).
  - `openrouter`: OpenRouter's OpenAI-compatible chat completions endpoint (`https://openrouter.ai/api/v1/chat/completions`), called with `httpx` directly. It exists to develop and test with free models; its runs are kept apart from the research data.
- **Model:** `llm.model`, default `claude-sonnet-5-5` (Claude Sonnet 5.5). The default is a starting value; the model id is logged in `task_start.config` and in every `index.jsonl` row. With `openrouter`, `llm.model` is an OpenRouter model id and must be set explicitly (a config error otherwise).
- **Thinking:** minimal, via `llm.thinking = "between_tools"`: no extended thinking, but not strictly zero thinking output (below). "Thinking off" in these docs means this setting. `llm.thinking` applies to `anthropic` only: with `openrouter` it is ignored (not sent, and `null` in `index.jsonl`).

An alternative LLM layer (Jev, a "TypeSafe AI" decision model) is under consideration, not decided ([roadmap.md](../../docs/roadmap.md#open-questions)).

## The request

`AnthropicPlanner` is built with the process's `PromptSurface` (system blocks and tool definition); `plan()` takes only the per-call user message, call index, deadline, stop event and retry callback, and sends exactly this (one request per attempt):

```python
client = anthropic.Anthropic(api_key=api_key, max_retries=0)  # own retries, below
client.with_options(timeout=min(llm.request_timeout_s, remaining_task_s)).messages.create(
    model=llm.model,  # "claude-sonnet-5-5"
    max_tokens=llm.max_tokens,  # 8192
    system=[
        {"type": "text", "text": system_text},
        {"type": "text", "text": "## Skills\n" + catalog, "cache_control": {"type": "ephemeral"}},
    ],
    tools=[submit_plan_definition],  # the only tool; no "strict"
    tool_choice={"type": "auto"},
    thinking={"type": llm.thinking},  # "between_tools"
    messages=[{"role": "user", "content": user_message}],
)
```

Nothing else is sent: no `temperature` or other sampling parameter, no `output_config` (so effort is the model's default), no streaming, no fallback models, no beta headers. The one `cache_control` breakpoint (5-minute TTL) is on the last static block, the catalog; tools come before the system blocks in the cached prefix, so it covers the tool definition, the system text and the catalog, and never the user message (Design decisions). The system blocks, tool definition and user message are described in [loop-and-context.md](loop-and-context.md#context-layout).

### OpenRouter request

`OpenRouterPlanner` takes the same surface and arguments and sends the same content in the OpenAI-compatible shape, one `POST` per attempt with `Authorization: Bearer $OPENROUTER_API_KEY` and timeout `min(llm.request_timeout_s, remaining_task_s)`:

```json
{
  "model": "<llm.model>",
  "max_tokens": 8192,
  "messages": [
    {"role": "system", "content": [{"type": "text", "text": "<system_text>"}, {"type": "text", "text": "## Skills\n<catalog>"}]},
    {"role": "user", "content": "<user_message>"}
  ],
  "tools": [{"type": "function", "function": {"name": "submit_plan", "description": "...", "parameters": {"...": "submit_plan input_schema"}}}],
  "tool_choice": {"type": "function", "function": {"name": "submit_plan"}}
}
```

The two system blocks stay two text parts of one system message. The tool is the logged `tool_schema` wrapped as a function tool (`input_schema` becomes `parameters`); `task_start.tool_schema` holds the unwrapped definition. `tool_choice` forces the `submit_plan` call, unlike the Anthropic request (Design decisions). Nothing else is sent: no `thinking` or reasoning setting, no sampling parameters, no provider routing preferences, no streaming. Whether a given free model supports tool calls (or honours the forced choice) is the model's affair: one that ignores the tool gives `no_tool_call` rejections, handled as for Anthropic.

### Sonnet 5.5 parameter constraints

Sonnet 5.5 returns HTTP 400 for three things an earlier design relied on. A 400 is not retried, so each would end every task `LLM_ERROR`. The request is shaped around them:

| Sonnet 5.5 rejects | What we send instead | Consequence |
|---|---|---|
| Forced `tool_choice` (`{"type": "tool"}` / `"any"`) | `tool_choice={"type": "auto"}`; `submit_plan` is the only tool and the system text asks for exactly one call | The model is asked, not forced, to call the tool. A reply without the call is invalid and gets the one schema retry, then `LLM_INVALID`. |
| A non-default `temperature` (or other sampling parameter) | Nothing; there is no `temperature` config key (adding one is an unknown-key error) | Planning is **not deterministic**. Repeated runs of the same task can differ. |
| `thinking: {"type": "disabled"}` | `thinking={"type": "between_tools"}` | See below. |

**Thinking.** On Sonnet 5.5, `between_tools` is the lowest thinking setting: the model does no extended thinking; short progress notes it writes between tool calls may still come back as `thinking` blocks. Thinking cannot be switched off completely on Sonnet 5.5 (`disabled` is rejected), so "thinking off" means this lowest setting, not zero thinking output. Any such blocks are logged in `llm_response.content`; that their tokens are counted in `usage` is *unverified on the live API*, since no `thinking` block has been returned there yet ([status](#live-api-verification-status)). It is accepted only at effort `high` or below; we send no effort, so the model default (`high`) applies. It takes no other field inside `thinking`. The other allowed value, `llm.thinking = "adaptive"`, lets the model think and is meant only as a deliberate experimental condition; `thinking` is logged in every `index.jsonl` row. `between_tools` is accepted by Sonnet 5.5 only: to run another model, set `llm.thinking = "adaptive"` (which means thinking on) or change the code.

**`max_tokens` 8192** (tunable), for every provider, is headroom against cut-off replies. It is only a ceiling: cost and latency follow the tokens actually generated, and it affects measurements only if a reply would be cut off. A 5-step plan at `between_tools` needs far less, but reasoning models can spend thousands of tokens reasoning before they write `submit_plan`. A reply cut off at the limit is invalid (below).

### Live-API verification status

**Anthropic: verified** on the live API with Sonnet 5.5 at `between_tools` (`logs/anthropic/real/`, 2026-11-26, 14 tasks, 90 calls). The request above (`between_tools` thinking, no `tool_choice` so the API default auto applies, the `submit_plan` tool definition) is accepted; every reply came back with `stop_reason` `tool_use`, content blocks of type `text` and `tool_use` only, and a `usage` object carrying `input_tokens`, `output_tokens`, `cache_creation_input_tokens` and `cache_read_input_tokens`, as [Response handling](#response-handling) expects. No `thinking` block was returned, so whether thinking tokens are counted in `usage` is still unverified. The prompt-caching request (the cache breakpoint on the catalog block) was not part of those runs and is also unverified. The remaining check is the live test with an API key ([testing.md](../../tests/docs/testing.md)), tracked in [roadmap.md](../../docs/roadmap.md#pending-human-work).

**OpenRouter: verified** on the live API with several free models (`logs/openrouter/real/`). The request above (function tool, forced `submit_plan` `tool_choice`, two-part system message) is accepted; replies come back with `finish_reason` `tool_calls` (or `length` when cut off) and a `usage` object carrying `prompt_tokens` and `completion_tokens`, as [Response handling](#response-handling) expects. Free-tier models also return HTTP 429, 403 and 404 for some model ids; these go through the [retry rules](#infrastructure-retries).

## Response handling

`AnthropicPlanner` returns the reply unvalidated: every `tool_use` block, in reply order and whatever its name, as `LLMResult.tool_calls` (`ToolCall` in `models.py`: `name` and the raw `input`); `thinking` and `text` blocks are skipped. The loop then checks it with `planning.validation.check_reply` (the tool calls, `LLMResult.cut_off` and the registry). It first merges the tool calls into one plan input (below), coerces its params ([loop-and-context.md](loop-and-context.md#plan-validation)), and then checks, in this order ([loop-and-context.md](loop-and-context.md#design-decisions)):

1. `stop_reason == "max_tokens"` → invalid, `rejection_kind = "max_tokens"`, error `reply hit the output token limit before submit_plan was complete; reason more briefly and submit the plan sooner`. The merged input, if any, is logged but not validated.
2. No tool call at all (for example a text-only reply) → invalid, `rejection_kind = "no_tool_call"`, error `no submit_plan call in reply`.
3. A tool call before the end of the sequence whose name is neither `submit_plan` nor a registry skill → invalid, `rejection_kind = "schema"`, one error per such call: `unknown tool '{name}'; submit the plan with submit_plan`.
4. The merged input is validated ([loop-and-context.md](loop-and-context.md#plan-validation)); `rejection_kind` is `horizon`, `schema`, `semantic` or `none`. The horizon, the pre-check and the motion budget apply to the merged sequence.

**Merging the tool calls.** `submit_plan` is the only declared tool, but Sonnet 5.5 sometimes answers with `tool_use` blocks named after skills (for example `turn` with `{"direction": "left", "angle_deg": "90"}`). `planning.validation.merge_tool_calls` reads the calls in order:

- A call named after a registry skill adds one step `{skill: name, params: input}`.
- A `submit_plan` call adds its own steps after those, keeps its `status` and `message`, shifts an integer `replan_after` by the number of steps before it, and ends the sequence. Calls after it are dropped.
- A `submit_plan` with a final status (`DONE`, `ABORT`, `ASK`) after skill calls: the skill calls are dropped and the final status wins. A final status is only possible through `submit_plan`.
- Skill calls only: the plan is `status PLAN` with those steps, no `replan_after` and no `message`. Text blocks in the reply are logged in `llm_response.content` only.

The `plan` record carries how the plan was made (`plan_path`: `submit_plan`, `skill_calls` or `mixed`), every param coercion and every dropped call with its reason ([run-log.md](run-log.md#plan)). An invalid reply logs the merged input as `plan_invalid.tool_input`. A plan made only of skill calls has no `watch` or `stop_on` (a skill call carries only params); a `mixed` plan takes `watch` from its `submit_plan` part, and `stop_on` only on the steps that part lists ([loop-and-context.md](loop-and-context.md#watch)).

All content blocks, `usage` (verbatim), `stop_reason`, latency, attempts, `response_id` and `request_id` are logged in the `llm_response` record ([run-log.md](run-log.md)). A reply with `stop_reason = "refusal"` (Sonnet 5.5 safety classifiers) has no tool call, so it is handled as `no_tool_call`; there is no special handling and no fallback model.

**OpenRouter replies** go through the same checks and the same merge. `OpenRouterPlanner` takes every tool call of the first choice's `message.tool_calls`, in order (a missing function name is an empty name, so an unknown tool), and parses each `arguments` JSON string; text that is not valid JSON is kept as the raw string and fails schema validation. `stop_reason` is the first choice's `finish_reason`, verbatim: `length` is treated like `max_tokens` (step 1, `CUT_OFF_STOP_REASONS` in `llm/client.py`, read through `LLMResult.cut_off`), and a reply without a tool call (`stop`, `content_filter`, `error` or none) is `no_tool_call`. The request still forces `submit_plan`, so skill-named calls are not expected from OpenRouter: on 2026-11-30, `nvidia/nemotron-3.5-super-vl:free` on the stub (3 tasks, 6 calls) gave only `plan_path: submit_plan`, with no coercions, dropped calls or schema retries. Whether OpenRouter would pass skill-named calls through is unknown, as none were produced; if one arrives it is merged like an Anthropic block. The request is unchanged. `usage` is OpenRouter's usage object and `content` the full `choices` list, both verbatim (no conversion to the Anthropic shape); `response_id` is the generation `id` and `request_id` is null.

## Schema retry

An invalid reply (any non-`none` rejection kind) gets exactly **one** retry:

- The same system blocks and tool. The user message is rebuilt from the current task state, plus the Rejection section with one line per error ([loop-and-context.md](loop-and-context.md#user-message)). Nothing else changed since the original request, so it differs from it only in the Budget's model-call count, which includes the rejected call.
- The retry's return reason is `schema_retry`; the `llm_request` record's `retry_of` holds the reason being retried.
- The retry is an LLM call and counts toward `loop.max_llm_calls` (checked before it is sent).
- If the retry is also invalid, the task ends `LLM_INVALID`.
- Invalid replies never count as failures. Each invalid reply is logged as `plan_invalid` with its `rejection_kind`.

## Horizon rejection

A plan with more steps than `loop.planning_horizon` is **rejected as a whole and retried, never truncated**. The horizon is stated three times: in the system text, as `maxItems` in the tool schema, and by validation.

Every such reply is logged as `plan_invalid` with `rejection_kind = "horizon"` (with the raw tool input, `steps_in_plan` and `horizon`), and `task_end.horizon_rejections` counts them, so the rate can be measured per condition.

**Monitoring rule.** Watch the horizon-rejection rate in the run logs (`plan_invalid` records with `rejection_kind == "horizon"`). Even 1 in 100 calls is a lot. If the rate is high, inspect those plans and either switch to truncation or fix it another way, for example by stating the horizon more prominently. This is an open question until there is data ([roadmap.md](../../docs/roadmap.md#open-questions)).

## Infrastructure retries

The SDK's own retries are disabled (`max_retries=0`); `AnthropicPlanner` retries itself so that every retry is logged and bounded by the task's deadline.

- **Retryable:** connection errors (including timeouts) and HTTP 408, 409, 429 and every status ≥ 500 (including 529 overloaded). Anything else (for example a 400) is not retried.
- **Attempts:** up to `len(llm.infra_backoff_s)` (2) retries. Before retry *i*, sleep `llm.infra_backoff_s[i]` (`[1.0, 4.0]`). A numeric `retry-after` header can raise the sleep, capped at 30 s.
- **Per-attempt timeout:** `min(llm.request_timeout_s, remaining task time)`.
- **Stop and deadline:** before each attempt, a passed deadline raises an interrupt (task ends `TIME_LIMIT_EXCEEDED`) and a stop request raises one (task ends `STOPPED`). If the sleep would reach the deadline, the task ends `TIME_LIMIT_EXCEEDED` at once. The backoff sleep wakes on a stop request. A request already in flight is not cancelled; the stop takes effect when it returns.
- **Exhausted or non-retryable:** the task ends `LLM_ERROR` with detail `{ErrorClass} {status}`.
- **OpenRouter:** the same rules and the same loop (`call_with_retries` in `llm/retry.py`), classified on `httpx` errors: any `httpx.TransportError` (connection error or timeout; `status_code` null) and an `httpx.HTTPStatusError` with a retryable status are retried. A body with an `error` object and no `choices` (OpenRouter can return one with HTTP 200) is an `OpenRouterError` whose status is the error's numeric `code`, retried by the same status rule; an unparseable body is an `OpenRouterError` without a status and is not retried. `retry-after` is honoured as above. Error classes in `llm_retry` and the `LLM_ERROR` detail are these (for example `HTTPStatusError 400`, `ReadTimeout`).
- Each retry writes an `llm_retry` record (call index, attempt, error type, status code, attempt latency, sleep). Retries are neither LLM calls nor failures; `llm_response.attempts` and `total_ms` include them, `latency_ms` covers the successful attempt only.

## Design decisions

- **Claude Sonnet 5.5 as the planner, with the request shaped to what it accepts.** When an earlier design (forced `tool_choice`, a fixed `temperature`) turned out to be rejected by Sonnet 5.5, the request was changed rather than the model. Rejected: switching to an older model that still accepts forced tool choice and `temperature` (such as Opus 4.6).
- **Thinking at its lowest setting (`between_tools`), called "thinking off".** Thinking adds variable latency and output tokens, and those are measured variables. Sonnet 5.5 does not allow `disabled`, so the lowest accepted setting is used and kept constant for the study; `adaptive` exists only as a deliberate experimental condition.
- **Auto `tool_choice` plus one schema retry.** Forced tool choice is unavailable on Sonnet 5.5; a missing call is treated like any other invalid reply, so it is measured rather than hidden.
- **Skill-named tool calls are accepted as plan steps; `submit_plan` stays the only declared tool.** In real runs about 1 in 11 Sonnet 5.5 calls answered with `tool_use` blocks named after undeclared skills, and rejecting the whole reply as `no_tool_call` cost a call (about 3 s and one of the call budget) each time; it caused both `CALL_BUDGET_EXHAUSTED` runs seen. Forcing `tool_choice` is not possible on Sonnet 5.5, so the dispatcher is lenient instead: it merges the calls in order into one plan, coerces param types from `skill.toml`, and logs the path, every coercion and every dropped call so nothing is silent. `DONE`, `ABORT` and `ASK` stay reachable only through `submit_plan`, and a name that is neither still gets the schema retry. The tool list, system text and registry hash are unchanged. Rejected: declaring every skill as a tool too, which changes the tool list and the registry hash and duplicates the catalog, when the API already returns the undeclared names. Accepted risk: if the API stops returning undeclared names, behaviour falls back to the `no_tool_call` schema retry.
- **Forced `tool_choice` for OpenRouter only.** Free models often answer in plain text under `auto`, which costs a `no_tool_call` schema retry and free-tier quota; forcing `submit_plan` avoids that. The Anthropic request keeps `auto` (Sonnet 5.5 rejects a forced choice), so the research request and golden files are unchanged. The `no_tool_call` check stays, because a model or provider may ignore the forced choice. Rejected: `auto` for OpenRouter too, which mirrored Anthropic but wasted retries on free models.
- **No `temperature`.** Not possible on Sonnet 5.5. The cost is non-deterministic planning; the study must account for run-to-run variation.
- **Non-strict tool mode.** Strict mode cannot enforce `maxItems` or numeric ranges, and it injects an extra system prompt that distorts token counts. The dispatcher's own validation is the enforcer.
- **`max_tokens` 8192 for every provider.** At 2048, reasoning models on OpenRouter spent the whole cap on reasoning alone; each such call took 18–60 s and returned an invalid `max_tokens` reply. The value is only a ceiling, so replies that fit under 2048 are unchanged in cost and latency, and no Claude research runs used the old value. The cost: a runaway reply can run about 4× longer before it is cut off; the task time limit still bounds it. Rejected: raising it only for OpenRouter, which would give the providers different request parameters for no gain.
- **The cut-off error advises briefer reasoning, not only a shorter plan.** A reasoning model can spend the whole output cap on reasoning before it writes the `submit_plan` call, so the retry message names the output limit and asks the model to reason more briefly and submit the plan sooner. Rejected: "keep the plan shorter", which blamed the plan when no plan had been written.
- **Reject, never truncate, over-long plans**, with the rate logged and a rule for revisiting the choice (above). Truncation would run a plan the model never made and corrupt the data.
- **Exactly one schema retry**, then `LLM_INVALID`: bounded cost, and a second invalid reply is itself a measurable outcome. Invalid replies are LLM calls but never failures.
- **The schema retry's user message is rebuilt, not copied.** It goes through the same context builder as every request, so the Budget's model-call count includes the rejected call and stays true to the count the call budget checks. Rejected: resending the original message byte for byte, which showed the model one call fewer than it had used.
- **Own infrastructure retries, logged separately, never counted as LLM calls or replans.** Transport problems must not distort the planning metrics. This replaces OpenClaw's provider retry; model failover is not covered, which is accepted ([architecture.md](../../docs/architecture.md#why-a-purpose-built-dispatcher)).
- **`anthropic` and `httpx` are imported lazily**, inside the planners and their retry classifiers. Importing it costs about 0.8 s, which every `go2 catalog`, `state` and `--reset-stub` and every stub run with the test planner would otherwise pay without calling the API. A fresh-interpreter test checks that the CLI transport does not import it.
- **The planner is built with the prompt surface; `plan()` takes only per-call arguments.** The system blocks and tool definition are fixed per process, so `app.make_planner(cfg, surface)` passes the one `PromptSurface` to `AnthropicPlanner` (and a test planner factory) at construction, and `PlannerClient` exposes it as `surface`. The dispatcher takes no surface of its own: it builds its run-log session from `planner.surface`, so what is logged is what the planner sends ([run-log.md](run-log.md#design-decisions)). Rejected: passing `system` and `tool_schema` on every `plan()` call, which repeated constants in each call and let a caller send something other than the logged surface.
- **OpenRouter as a second provider, through `httpx` directly.** It lets development and testing run on free models without paying for the Anthropic API. The endpoint is OpenAI-compatible and the request is small, so a hand-written `httpx` call (already a dependency) is enough and keeps the request exact and visible. Rejected: the `openai` SDK, a new dependency for one POST whose own retries would have to be disabled like Anthropic's.
- **Provider chosen by config (`llm.provider`), and logs separated by provider.** The provider is a condition of the run, so it lives with the other conditions in the config, is logged in `task_start.config` and `index.jsonl`, and selects the log folder ([run-log.md](run-log.md#design-decisions)). Rejected: a CLI-only switch, which would not be recorded with the config. `llm.thinking` is ignored for `openrouter` rather than rejected, because it has a default and rejecting would force every OpenRouter config to remove a key it never set; `llm.model` must be set explicitly because the Anthropic default is not an OpenRouter id.
- **OpenRouter replies are logged in their native shape.** `usage` and `content` (the `choices` list) are stored as OpenRouter returns them; the only mapping is `length` → the `max_tokens` check, and the index token columns, which read `prompt_tokens` / `completion_tokens` ([run-log.md](run-log.md#indexjsonl)). Converting to the Anthropic shape would lose fields and invent others; OpenRouter runs are never pooled with the research data, so a shared shape buys nothing.
- **One retry loop for both providers.** Each planner only maps its errors to (error class, status, retryable, `retry-after`); deadline, stop, backoff and `llm_retry` logging are shared, so the two cannot drift.
- **One module per provider in the `llm/` package.** The protocol and its errors (`client.py`), the shared retry loop (`retry.py`) and each provider (`anthropic_planner.py`, `openrouter_planner.py`) are separate modules, so a provider's lazy SDK import, request shape and error classification sit together and a new provider is one new module. `llm` imports `config`, `models` (for `StopCause`), the standard library, pydantic and the lazily loaded SDKs, and never `planning`, `context`, `registry`, `prompts`, the run log, the executor or a transport. The planners read the tool name from `surface.tool_schema["name"]` rather than from `planning.schema`. The loop (`task_runner.py`) is the one place that asks a planner and then checks the reply. Rejected: one `llm.py` for everything, which put both providers' SDK handling and the retry rules in one file.
- **`PromptSurface` as data in `llm/`, built by `context`.** The surface is what every planner sends, so its type lives in `llm/surface.py` as a plain frozen data class with no builder; `context.build_prompt_surface(registry, horizon)` fills it from the registry, the system text and the tool schema. `context` imports `llm.surface` and `planning`, and `llm` imports neither, so there is no import cycle and no type-checking-only import to hide one. Rejected: a top-level `surface.py` with a `build` method, through which `llm` would reach `planning`, `prompts` and `registry` just to name the type it sends.
- **Prompt caching for the static prefix (Anthropic), with one breakpoint on the catalog block** (user decision). The tool definition, system text and catalog are fixed per process (`PromptSurface`) and were about 3.0k of the about 3.6k input tokens per call in the 90 live Sonnet 5.5 calls of 2026-11-26, none of which read from the cache. At Sonnet 5.5 prices per million tokens (input $2, 5-minute cache write $2.50, cache read $0.10, output $10), caching that prefix is *estimated* to cut input cost by about 77% and total cost by about 57%; neither is measured. The latency gain is probably small and is also unmeasured ([roadmap.md](../../docs/roadmap.md#open-questions)). The default 5-minute TTL is used, and each read renews it. The prefix must reach the model's minimum cacheable length (512 tokens on Sonnet 5.5); a shorter one is not cached, with no error. `thinking` is fixed for the whole process, because changing it can invalidate the cache. There is no breakpoint in the user message, which is rebuilt for every call. The fixed texts, and so the registry hash, are unchanged. The cost is that `usage.input_tokens` no longer counts the whole prompt, so token comparisons must use the uncached-equivalent input, the sum of the three input fields ([run-log.md](run-log.md#llm_response)). Rejected: no prompt caching, which kept `input_tokens` equal to the full input and the conditions free of cache effects, but paid full price for the same prefix on every call; the logged cache fields still give the full input.
