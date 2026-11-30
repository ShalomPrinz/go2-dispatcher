# The loop and the context

How one task runs, what the model must return, how a plan is checked before it runs, what the model sees on each call, and how budgets end a task. The LLM request itself (model, parameters, retries) is in [llm.md](llm.md); the stop path and the meaning of the motion budget are in [safety.md](../../docs/safety.md).

## The loop

```
task text
  └─► [stop / deadline?] ─► [call budget left?] ─► build context ─► LLM call
          ▲                                                             │
          │                         invalid reply ─► one schema retry ─► still invalid → LLM_INVALID
          │                                                             │
          │                         DONE → DONE        ABORT → ABORTED  │
          │                         ASK → ASKED                         │
          │                                                             │ PLAN
          │                         pre-check (bounds on every step, motion budget up to stop_at)
          │                           rejected → failure +1 ────────────┤
          │                                                             ▼
          │                         run steps 1..stop_at: fresh state read, precondition, one subprocess each
          │                           read fails → StopMove → STATE_UNAVAILABLE (service dead → ROBOT_SERVICE_LOST)
          │                           precondition not met → PRECONDITION_FAILED (step not dispatched)
          │                           each ok step gets a verdict; every dispatched step gets fault detection
          │                           step fails or its verdict is failed → failure +1, rest abandoned
          │                           interrupted → STOPPED / TIME_LIMIT_EXCEEDED
          │                           robot service lost → fallback stop → ROBOT_SERVICE_LOST
          │                           stop failed, service alive → STOP_FAILED
          │                           after an ok turn / walk: watch (one vision request); a stop_on class seen → rest dropped
          └── return reason: plan_complete | checkpoint | failure | watch_hit          ◄┘
```

1. Before every LLM call: a requested stop ends the task `STOPPED`; a passed deadline ends it `TIME_LIMIT_EXCEEDED` (both send `StopMove`, see [safety.md](../../docs/safety.md)). If `loop.max_llm_calls` calls have been made, the task ends `CALL_BUDGET_EXHAUSTED`.
2. The context is built from scratch ([below](#context-layout)) and sent. Stop and deadline are checked again right after the reply, so a stop that arrives during a call never leads to a schema retry.
3. An invalid reply gets exactly one schema retry ([llm.md](llm.md#schema-retry)).
4. `DONE`, `ABORT` and `ASK` end the task with the model's `message` (`DONE` without one gets `operator_messages.DONE_DEFAULT_MESSAGE`). `ASK` is a clarifying question: the task ends `ASKED`, and the operator's answer is a new task that sees the question in its Previous task section ([below](#user-message)). None of the three sends a `StopMove`: a step has already ended when the model is called, so after earlier steps `ASK` leaves the robot as `ABORT` does.
5. `PLAN`: `stop_at = replan_after or len(steps)`. The whole plan is pre-checked ([below](#whole-plan-pre-check)). A rejected plan runs nothing: one failure is counted and the model is called again with reason `failure`.
6. Steps `1..stop_at` run in order. Before each step, stop and deadline are checked; then a fresh state is read through the robot service and the step's precondition is checked on it ([below](#preconditions)); then the step's motion cost is charged; the skill subprocess starts ([contract.md](../../contract/docs/contract.md#invocation)). Before a step whose skill declares `uses_vision` ([contract.md](../../contract/docs/contract.md)) the executor first makes sure the vision service runs and waits for it to be ready; that wait counts against the task time limit, not the step timeout ([running.md](../../docs/running.md#vision-service)). A robot service lost during a step ends the task `ROBOT_SERVICE_LOST` with no further call ([below](#robot-service-lost)). A step whose stop failed with the service alive ends it `STOP_FAILED`, also with no further call: the stop of a killed step, or the fallback stop after the robot service reports that a `StopMove` it sent on its own failed ([below](#stop-failed)).
   Every dispatched step with outcome `ok` gets a verdict from its own state samples; a step with any other outcome gets fault detection only and no verdict ([below](#verification)). A `failed` verdict on an `ok` step is a failure ([below](#what-counts)): it ends the plan like a failing outcome. The step keeps its outcome `ok`. `verified`, `unverified` and `unavailable` let the plan continue. The endings above (interrupted, service lost, `STOP_FAILED`) come first.
   After a `turn` or `walk` step (`planning.plan.WATCH_SKILLS`) with outcome `ok`, a verdict other than `failed` and no failed stop, the plan's watch runs ([below](#watch)) when its watch set is not empty. A `stop_on` class seen there ends the plan after that step.
7. After the plan:
   - a step failed (by its outcome or its verdict) → reason `failure`; the steps after it are listed as `[abandoned]`;
   - a `stop_on` class was seen after a step → reason `watch_hit`; the steps after it are dropped and not listed;
   - `stop_at < len(steps)` → reason `checkpoint`; the steps after `stop_at` are listed as `[pending]`;
   - otherwise → reason `plan_complete` (`replan_after == len(steps)` counts as complete).
8. The model is called again. A new plan always replaces the old one; leftover steps run only if the model includes them again.

Every task ends in one place. Inside the loop, an ending (outcome code plus the operator-message inputs and any `StopMove` result) is raised as `_TaskEnded` carrying an `_Ending`, always after any `StopMove` was sent; `run_task` catches it and calls `_end` once, which writes `task_end` and the index row. Any other exception ends the task `INTERNAL_ERROR` after a `StopMove`; this is also the fallback for a `_TaskEnded` raised outside the loop.

## Plan contract

The model answers every call through the single tool `submit_plan`. Its input is the plan (tool calls named after skills are also accepted as steps and merged into it, [llm.md](llm.md#response-handling)):

```json
{"status": "PLAN", "steps": [{"skill": "turn", "params": {"direction": "left", "angle_deg": 90}}], "replan_after": 1, "message": "optional"}
```

| Field | Meaning |
|---|---|
| `status` | `PLAN` (run the steps), `DONE` (task complete), `ABORT` (cannot or should not be done), `ASK` (ambiguous: a clarifying question for the operator). Matched case-insensitively after trimming. |
| `steps` | Ordered skill calls `{skill, params}`. At least one for `PLAN`, none for `DONE` / `ABORT` / `ASK`. At most `loop.planning_horizon`. |
| `replan_after` | Optional, `PLAN` only, `1..len(steps)`: run up to this step, then call the model again. |
| `watch` | Optional, `PLAN` only: COCO class names (`contract.vision.COCO_CLASSES`) to look for after each `turn` and `walk` step that ends ok ([below](#watch)). |
| `stop_on` | Optional, `PLAN` only: COCO class names that end the plan when one is seen after such a step. Each is watched too. Without `stop_on` nothing ends a plan early. |
| `message` | Required (non-blank) for `ABORT` and `ASK`: the text the operator receives (for `ASK`, the question). Asked for but optional for `DONE`: missing or blank, the operator gets `operator_messages.DONE_DEFAULT_MESSAGE`. Optional for `PLAN`: logged, and shown in the CLI trace and the Telegram progress message ([running.md](../../docs/running.md#progress-message)). |

The plan contract is the `dispatcher/planning/` package: the `Plan` model and `PlanStatus` (`plan.py`), the tool schema (`schema.py`), plan validation (`validation.py`), step bounds and the pre-check (`bounds.py`), the motion budget (`budget.py`) and step verification (`verification.py`). The tool definition is generated by `planning.schema.plan_tool_schema(horizon)`, with `maxItems` = the horizon and the `status` enum taken from `PlanStatus`. It and the system blocks are built once per process by `context.build_prompt_surface(registry, horizon)` as an `llm.surface.PromptSurface`, which the planner is built with and sends, the run log copies and `go2 catalog` prints for the current config. The request is sent non-strict, so the dispatcher's own validation enforces it.

## Plan validation

The loop checks every reply with `planning.validation.check_reply`, passing the reply's tool calls, whether the reply was cut off (`LLMResult.cut_off`) and the registry. It merges the tool calls into one plan input ([llm.md](llm.md#response-handling)), coerces its params (below), runs the reply checks, then `planning.validation.validate_tool_input` on the merged input, in this order. Every error becomes one line in the schema retry's Rejection section.

**Param coercion** (`planning.validation.coerce_params`), on every step of the merged input whose skill is in the registry, whether it came from a skill call or from `submit_plan`, by the param's `SKILL.md` type: for `number`, a numeric string (trimmed; an integer literal or a finite decimal, optionally with an exponent) becomes an int or a float; for `string` and `enum`, a string is trimmed. Anything else is left unchanged for the step bounds to judge. Every change is recorded in the `plan` record's `coercions` (step, skill, param, raw, value); none is silent. `SKILL.md` has no boolean param type, so there is no `"true"`/`"false"` coercion.

1. **Horizon**, on the raw input: more than `planning_horizon` steps → `plan has {n} steps; the maximum is {horizon}`. The plan is rejected, never truncated, and it is logged as `plan_invalid` with `rejection_kind = "horizon"` ([llm.md](llm.md#horizon-rejection)). Schema and semantic checks still run and add their errors.
2. **Schema** (pydantic `Plan`): unknown keys, wrong types (`replan_after` must be a strict integer, `message` a string). Each error is `{dotted location}: {message}` (`input: ...` when the whole input is wrong).
3. **Semantics**, only if the schema passed:
   - `status PLAN needs at least one step`
   - `status {s} must have no steps` (DONE / ABORT / ASK)
   - `status {s} needs a message` (ABORT / ASK, missing or blank)
   - `replan_after is only allowed with status PLAN`
   - `replan_after must be between 1 and {len(steps)}`
   - `watch and stop_on are only allowed with status PLAN`
   - `{stop_on|watch}: '{name}' is not a COCO class; closest: {up to 3 names}` (or without the `; closest` part when nothing is close), once per distinct unknown name, `stop_on` first. The suggestions come from `difflib.get_close_matches` over `COCO_CLASSES` (3 names, cutoff 0.5), as `detect_object` suggests for an unknown target.

`watch` and `stop_on` entries are trimmed and lowercased before validation, as `status` is uppercased. Too many classes is never an error: the watch set is cut to `MAX_WATCH_CLASSES` ([below](#watch)).

A plan is accepted only with no errors at all. Three more invalid replies are detected before validation ([llm.md](llm.md#response-handling)): a reply cut off at `max_tokens` (`reply hit the output token limit before submit_plan was complete; reason more briefly and submit the plan sooner`), a reply without any tool call (`no submit_plan call in reply`) and a tool call named neither `submit_plan` nor a skill (`unknown tool '{name}'; submit the plan with submit_plan`).

## Watch

A plan's **watch set** (`Plan.watch_targets`) is built in this order: the `stop_on` classes in order, then the `watch` classes in order, duplicates dropped, then only the first `planning.plan.MAX_WATCH_CLASSES` (5, *tunable*). If `stop_on` alone names more, its first 5 are kept. Classes cut off this way (`Plan.watch_dropped`) are neither watched nor stop the plan; they are logged as `plan.watch_dropped` ([run-log.md](run-log.md#plan)) and the model is not told. The stop set (`Plan.stop_targets`) is the `stop_on` classes inside the watch set. A plan made only of skill-named tool calls has no watch ([llm.md](llm.md#response-handling)); a `mixed` plan keeps its `submit_plan` part's.

**When.** After each `turn` and `walk` step (`planning.plan.WATCH_SKILLS`) that ends with outcome `ok`, a verdict other than `failed` and no failed stop, when the watch set is not empty. Nowhere else: not after another skill, a failed step or a rejected plan.

**How.** The loop calls `SkillExecutor.watch(targets, remaining_task_s, stop_event)` in the `step` phase. `Executor.watch` (`execution/watch.py`) first waits for the vision service as a `uses_vision` step does (`VisionSupervisor.ensure_ready`, [running.md](../../docs/running.md#vision-service)), then sends one `services.vision.client.detect_many` request for all classes, answered from one camera frame, with a reply wait of `REPLY_WAIT_S` (5 s, *tunable*, as `detect_object`), cut to the remaining task time. A stop that arrives during the ready wait skips the request; one that arrives during the request waits for its reply (at most `REPLY_WAIT_S`, with the robot still) and ends the task before the next step. The result is put on the step's `StepResult`: `watch` (`{class: {angle_deg, distance_m, confidence} | null}`, null for a class not seen, in watch-set order), `watch_ms` (the ready wait and the request, timed by the dispatcher) and `watch_error` (`{code, message}`). Any `DetectorError` (`VisionUnavailable`, `ServiceError`) becomes `watch_error` with `watch` null, and so does a stop during the ready wait (`vision_unavailable`, `stopped before detection`). The step is then recorded ([run-log.md](run-log.md#step_result)).

**Budgets.** The watch uses no step, failure, call, motion or horizon budget, and a watch error is not a failure. Its time counts against the task time limit (wall clock). Stop and deadline are checked before the next step or call, as after any step.

**Early exit.** When a stop-set class is seen (its entry is not null), the plan ends after that step, also on its last step or its `replan_after` step. The steps after it are dropped and not listed under Remaining plan. The model is called with reason `watch_hit`; the notice names the step and the classes seen.

## Step bounds

`planning.bounds.check_step` checks one step against its skill's `SKILL.md` declaration ([contract.md](../../contract/docs/contract.md#skillmd-frontmatter)) and collects every violation:

1. The skill exists, else `unknown skill '{s}'; available: {sorted names}` (nothing else is checked).
2. No undeclared params: `unknown parameter '{p}' for skill {s}`.
3. Required params present: `missing parameter '{p}' for skill {s}`.
4. Types, with no coercion beyond the logged param coercion above: `number` is an int or float, not bool, finite; `string` is non-empty after trimming (the trimmed value is kept); `enum` is a string whose trimmed, lower-cased value is in `values` (the normalised value is kept). A number too large to convert to float is a type violation. Message: `parameter '{p}' for skill {s} must be {expected}, got {repr}`, with `{expected}` one of `a finite number`, `a non-empty string`, `one of a, b, c`, and the repr cut to 40 characters.
5. Ranges (only for params whose type passed): `parameter '{p}' for skill {s} is {v:g}, outside {min:g} to {max:g}` (or `below the minimum {min:g}` / `above the maximum {max:g}` when one side is open).
6. Defaults are filled in for absent optional params, in frontmatter order.

The filled, normalised params are what is dispatched, logged and shown in the context. Skills do no param checks of their own: these step bounds and the whole-plan pre-check are the only param validation, and the dispatcher's parse of the response line against `SkillResponse` (defined in `contract/schema.py`, re-exported by `dispatcher/models.py`) is the only full check on a skill's response shape ([contract.md](../../contract/docs/contract.md)).

## Whole-plan pre-check

`planning.bounds.precheck` runs on every `PLAN` before any step starts:

1. `check_step` on **every** step of the plan, including steps after `stop_at`. The first step with violations rejects the plan: a step result with `outcome = "rejected"`, `error_code = "bounds"`, the raw params, and all its violations joined with `; ` (cut to 200 characters).
2. If all steps pass, the motion budget is simulated over steps `1..stop_at` only, in order, on a copy of the task's budget starting from its current usage. The first step that would go over a limit rejects the plan with `outcome = "motion_budget_exceeded"` and the message `this step needs {need:g} {unit} of {kind} but only {left:g} {unit} remain for this task` (`kind` is `travel` in `m` or `rotation` in `deg`, travel checked first; values rounded to 2 decimals).

A rejection is recorded as one step result with no dispatch index, counts as one failure, and leads to a `failure` call. After a rejection, **every** step of the plan is listed as `[abandoned]` under Remaining plan, including the rejected one. Rejected steps are never charged to the motion budget. What the budget means and why it exists: [safety.md](../../docs/safety.md#motion-budget).

## Preconditions

Before each step the loop reads a fresh state through the robot service (`Executor.fresh_state(start=False)`, the same read as at task start, but it never starts a dead service). The read becomes the last known state. Then the skill's `requires` (`SKILL.md` frontmatter, [contract.md](../../contract/docs/contract.md#expectations-and-preconditions)) is checked: the current posture must be one of `requires.posture`; a skill without `requires` is not checked.

- **Service dead or unreachable** (not running, or no answer): handled like a robot service lost during a step ([below](#robot-service-lost)): the fallback `StopMove` (reason `robot_service_lost`, with `service_lost` set) and the task ends `ROBOT_SERVICE_LOST`. The step is not dispatched.
- **Read fails otherwise** (no state message, link down): the loop sends `StopMove` (reason `state_unavailable`) and ends the task `STATE_UNAVAILABLE`, as for a failed task-start read. The step is not dispatched.
- **Precondition not met**: the step is not dispatched, the rest of the plan is abandoned, a `precondition_failed` record with the observed state is written ([run-log.md](run-log.md#precondition_failed)) and the task ends `PRECONDITION_FAILED`, with no further LLM call and no `StopMove` (the previous step already ended its own motion). It is not a step result and not a failure: `task_end.failures` and `rejections` do not count it.

The model reads the preconditions from each skill's `Requires` body section; `requires` is the check the dispatcher enforces.

## Verification

Every dispatched step with outcome `ok` gets a verdict in `StepResult.verification` (`dispatcher/planning/verification.py`), built from two separate checks on the step's own response: fault detection and goal verification.

A dispatched step with any other outcome (`error`, `timeout`, `malformed`, `interrupted`) gets fault detection only: goal verification does not run, `verification` is `null` and `faults` lists what was detected. `verification = null` so means "not checked": the step was not dispatched (pre-check rejection, with `faults` always empty), or the step itself did not end `ok`.

| Verdict | Meaning |
|---|---|
| `verified` | No fault, and the measured outcome matches the skill's `expect`. |
| `failed` | A fault was detected, or the measured outcome contradicts `expect`. |
| `unverified` | The skill declares no `expect`, and fault detection found nothing. |
| `unavailable` | A state the check needs is missing: no response, no `state_after` (fault detection needs it for every skill), or no `state_before` / field for the expectation. |

"Could not check" is never `verified`.

**Escalation.** A `failed` verdict on a step with outcome `ok` is a failure (`StepResult.is_failure`, [below](#what-counts)): the failure count goes up by one, the rest of the plan is abandoned and the model is called again with reason `failure`, or the task ends `FAILURE_BUDGET_EXHAUSTED` when the count reaches `loop.max_failures`. This holds for a detected fault as for a missed goal; the model decides whether to recover or return `ABORT`. The step outcome is not rewritten. A step whose outcome already fails has no verdict and counts once. The other three verdicts never stop a plan. What the model reads about the verdict is in [User message](#user-message).

**Fault detection** is universal: it needs no knowledge of the step. Each detected fault is listed in `StepResult.faults`, and any fault forces `failed`.

| Fault | Signal | Threshold (*tunable*, *unverified* on the robot) |
|---|---|---|
| `fallen` | `state_after.imu_rpy` roll or pitch | \|roll\| or \|pitch\| > `FALLEN_TILT_RAD` = 0.5 rad (about 29°) |
| `fault_mode` | `state_after.mode` | in `FAULT_MODES` = {7} (damping in Unitree's sport mode list) |
| `command_rejected` | the skill's error code | `sdk_error`: an SDK call returned non-zero ([contract.md](../../contract/docs/contract.md#error-codes)) |

The values are module constants in `dispatcher/planning/verification.py`, next to the rule that reads them, like the posture-rule bounds in `services/robot/backends/real.py`. 0.5 rad is about 3.5 times the largest roll or pitch in the robot's standing samples (0.14 rad) and well short of a fall on the side (π/2); mode 7 is the stub's assumed fall signature ([robot.md](../../services/robot/docs/robot.md#open-robot-side-questions)). Foot force is not used: `rt/sportmodestate` reports it as zeros on this robot. A stuck robot has no universal signature in `state_after` (the command is stopped by then): a stuck `turn` fails its yaw expectation, a stuck `walk` its position expectation once `walk` declares one.

**Goal verification** is per skill, from `expect` ([contract.md](../../contract/docs/contract.md#expectations-and-preconditions)), measured on the step's `state_before` and `state_after`; every key given must hold. `posture` compares `state_after.posture` (`unknown` with no `body_height` is `unavailable`, any other mismatch `failed`); `mode` compares `state_after.mode`; `yaw_delta` compares the signed yaw change with `YAW_SIGN[direction] × angle` within the tolerance, wrapped to ±180°; `position_delta` compares the planar distance `hypot(Δx, Δy)` between `state_before.position` and `state_after.position` with the distance param within `tolerance_m`, direction not checked (a missing `position` on either sample is `unavailable`); `self_reported` holds when the skill's `status` is `ok`, which it is on every step that gets a verdict. Any key `failed` gives `failed`; else any key `unavailable` gives `unavailable`. A key `verification.py` does not measure gives `unavailable`, so an expectation with nothing checked is never `verified`. Dead reckoning from the commanded velocity is never a measurement; `position` is the robot's odometry estimate.

## Step outcomes

Every recorded step has one outcome:

| Outcome | `error_code` | Source | Failure? |
|---|---|---|---|
| `ok` | — | skill response `status = ok` | only with verdict `failed` ([above](#verification)) |
| `error` | the skill's code ([contract.md](../../contract/docs/contract.md#error-codes)) | skill response `status = error` | yes |
| `error` | `robot_service_lost` | the robot service was lost during the step: the step was killed with it, or the skill had already exited when the loss was detected (a missed `ping` or a failed `disarm`), whatever it replied; or the step could not be armed and never started. Message `stopped: the robot control service was lost` | yes |
| `timeout` | `timeout` | killed after `POLICY.timeout_s(params)`; message `killed after {timeout_s:g}s timeout` | yes |
| `malformed` | `malformed` | no valid response line; message `skill process exited with code {rc} without a valid response` | yes |
| `rejected` | `bounds` | pre-check, before anything ran | yes |
| `motion_budget_exceeded` | `motion_budget_exceeded` | pre-check, before anything ran | yes |
| `interrupted` | `stopped_by_operator` / `task_time_limit` / `shutdown` | killed by a stop, the task time limit or shutdown; ends the task | no |

## What counts

**A failure** is a step outcome of `error`, `timeout`, `malformed`, `rejected` or `motion_budget_exceeded`, or a step with outcome `ok` and verdict `failed`. One predicate, `StepResult.is_failure`, decides it for the loop, the count and the transports. Each step counts at most once. Checkpoints, completed plans, invalid LLM replies, infrastructure retries, `interrupted` steps (they have no verdict) and precondition violations are not failures. `task_end.rejections` counts the two pre-check outcomes separately, so they can be told apart in analysis.

**An LLM call** is one request that got a response back, valid or not. A schema retry is an LLM call. Infrastructure retries are not separate calls; a call that ends without a response (LLM unreachable, or interrupted while retrying) is not counted ([llm.md](llm.md#infrastructure-retries)).

## Return reasons

The reason for each call is logged on every `llm_request` record and selects the Notice the model sees.

| Reason | When |
|---|---|
| `initial` | first call of the task |
| `plan_complete` | the previous plan ran to the end |
| `checkpoint` | the plan had `replan_after` < its length |
| `failure` | a step failed (a failing outcome, or outcome `ok` with verdict `failed`), or the plan was rejected |
| `watch_hit` | a `stop_on` class was seen in the watch after a step ([above](#watch)); the rest of the plan was dropped |
| `schema_retry` | the previous reply was invalid; the original request's notice is kept, plus the Rejection section |

The loop carries the reason together with the Remaining plan and the notice values in one frozen `context.Feedback`, built by one constructor per reason (`plan_complete`, `checkpoint`, `failure`, `watch_hit`). The notice texts are in `prompts.py` (exact text in `dispatcher/tests/golden/fixed_texts.txt`). In the `failure` notice, `{n}` is the step's position in its plan (1-based), not the task-wide index, and `{outcome}` is the step outcome, or `verification failed` (`prompts.VERIFICATION_FAILED`) for an `ok` step with a `failed` verdict. In the `watch_hit` notice, `{n}` and `{skill}` are the step after which the class was seen (position in its plan) and `{classes}` the stop-set classes seen, in watch-set order, joined with `, `.

### Robot service lost

The executor reports a step during which the [robot service](../../docs/running.md#robot-service) was lost (`ExecResult.service_lost`, read from its stop's `service_lost`, [execution.md](execution.md#results)) after it has SIGKILLed the service and the skill process group and run the fallback `stop_move` ([safety.md](../../docs/safety.md#robot-service-lost)). This includes a step that could not be armed and never started, and a step whose skill exited before the loss was detected. Unless another cause (a stop, the step timeout, the time limit or shutdown) killed the step, its outcome is `error` with `robot_service_lost`, whatever the skill replied; the reply stays in `response`. The step is recorded with that outcome, then the stop. The dispatcher then ends the task `ROBOT_SERVICE_LOST`, with no further LLM call. The operator message says whether the fallback stop was confirmed.

The service stays down until the next task's [fresh state read](../../docs/running.md#robot-service) starts it; a failed start ends that next task `STATE_UNAVAILABLE`. A step never starts the service (`Executor.run` only arms it, and the pre-step read is made with `start=False`), so one task uses one service process, from the read to `task_end`. A service that dies between steps is seen by the next pre-step read, which ends the task `ROBOT_SERVICE_LOST` the same way, with the fallback `StopMove` ([above](#preconditions)).

A loss during a step that a stop, the time limit or shutdown interrupted ends the task with that outcome instead; only the stop path changes. A stop that arrives after the loss was detected does not change the outcome: the fallback stop already covers it, and the `stop_requested` record shows it.

### Stop failed

Within a task there is no LLM call without a confirmed stop. When a step comes back with a `stop_move` that is not `ok` and the service was not lost, the step and the stop are recorded and the dispatcher ends the task `STOP_FAILED` ([safety.md](../../docs/safety.md#stopmove-failure)). The step still counts as a failure, but this ending comes before the failure budget check. An `interrupted` step keeps its outcome (`STOPPED`, `TIME_LIMIT_EXCEEDED`) and a lost service keeps `ROBOT_SERVICE_LOST`; both already end the task, and their message ends with `operator_messages.STOP_MOVE_WARNING`. The next task is not gated; the warning is the safeguard ([safety.md](../../docs/safety.md#stopmove-failure)).

A step the executor did not stop can still bring a stop. The `disarm` after every such step reports in `stop_failed` whether the latest `StopMove` the robot service sent on its own for that step failed: ending a `move` primitive, at the lease deadline, on the lease connection's EOF, or on the `disarm` itself ([service.md](../../services/robot/docs/service.md#robot-service)). If it did, the executor runs the fallback `stop_move` with the service kept, as after a non-zero `stop_sent`, and returns it as the step's `stop_move` with `reason` `service_stop_failed` ([run-log.md](run-log.md#stop_move)). A confirmed fallback leaves the step an ordinary result and the task goes on; a failed one ends the task `STOP_FAILED` as above, whatever the step's own outcome.

## Budgets and limits

| Limit | Config | Checked | Effect |
|---|---|---|---|
| Failure budget | `loop.max_failures` | right after the failure that reaches it (no further LLM call) | `FAILURE_BUDGET_EXHAUSTED` |
| Call budget | `loop.max_llm_calls` | before every call, including a schema retry | `CALL_BUDGET_EXHAUSTED` |
| Task time limit | `loop.task_time_limit_s` | before each call and step, during LLM retry backoff, and by the executor while a step runs; the watch's time counts against it | `TIME_LIMIT_EXCEEDED` |
| Horizon | `loop.planning_horizon` | on every reply | invalid reply → schema retry |
| Motion budget | `motion_budget.*` | pre-check, over steps `1..stop_at` | `motion_budget_exceeded` failure |
| Step timeout | the skill's `POLICY.timeout_s(params)` | by the executor | `timeout` failure |

All values are starting values and *tunable* ([configuration.md](../../docs/configuration.md)).

### Horizon and call budget

`planning_horizon` and `max_llm_calls` interact. At horizon 1 every step needs its own call, plus a final call for `DONE`: a 10-step task needs at least 11 calls at horizon 1 but can need 3 at horizon 5. With one `max_llm_calls` for all conditions, long tasks at a small horizon can end `CALL_BUDGET_EXHAUSTED`, so that outcome's rate partly reflects the cap. Both values are logged with every task (`task_start.config`, `index.jsonl`). Choosing `max_llm_calls` per condition is open ([roadmap.md](../../docs/roadmap.md#open-questions)).

## Task outcomes

| Outcome | When |
|---|---|
| `DONE` | the model returned `DONE`; the operator gets the model's `message`, or `operator_messages.DONE_DEFAULT_MESSAGE` if it is missing or blank |
| `ABORTED` | the model returned `ABORT`; the operator gets the model's `message` |
| `ASKED` | the model returned `ASK`, in a first plan or on a replan; the operator gets `Question: {message}` |
| `STOPPED` | operator stop or shutdown |
| `TIME_LIMIT_EXCEEDED` | task time limit reached |
| `FAILURE_BUDGET_EXHAUSTED` | failures reached `max_failures` |
| `CALL_BUDGET_EXHAUSTED` | `max_llm_calls` reached |
| `LLM_INVALID` | a reply and its schema retry were both invalid |
| `LLM_ERROR` | LLM unreachable after infrastructure retries, or a non-retryable API error |
| `STATE_UNAVAILABLE` | the task-start state read through the robot service failed, and no LLM call was made; or a pre-step read found no state message or the link down, and the step was not dispatched ([above](#preconditions)) |
| `PRECONDITION_FAILED` | the robot's posture from the pre-step read did not meet the next step's `requires`; the step was not dispatched and no further LLM call was made ([above](#preconditions)) |
| `ROBOT_SERVICE_LOST` | the robot service was lost during a step, or a pre-step read found it dead or unreachable ([above](#robot-service-lost)) |
| `STOP_FAILED` | a step's stop failed with the service alive (the stop of a killed step, or the fallback after the service reported a failed `StopMove` of its own); no further LLM call was made in this task ([above](#stop-failed)) |
| `INTERNAL_ERROR` | unhandled exception in the dispatcher |

`models.StopCause` maps each interrupt cause to its outcome (`operator` and `shutdown` → `STOPPED`, `task_time_limit` → `TIME_LIMIT_EXCEEDED`) and to what a killed step reports; its values are the logged `reason` and `cause` strings.

The other outcomes get a fixed operator message from `operator_messages.operator_message`, filled from `operator_messages.OutcomeFacts` (exact texts in `dispatcher/tests/golden/fixed_texts.txt`). `LLM_ERROR` names the error class and HTTP status (for example `RateLimitError 429`); `STATE_UNAVAILABLE` names why the read failed; `PRECONDITION_FAILED` names the skill, its allowed postures and the observed posture (from `OutcomeFacts.precondition`); `ROBOT_SERVICE_LOST` says whether the fallback stop was confirmed (`operator_messages.SERVICE_LOST_*`); `STOP_FAILED` says the robot may still be moving and relies on the warning below to tell the operator to stop it; `FAILURE_BUDGET_EXHAUSTED` names the last failure's skill and message (for an `ok` step with a `failed` verdict: the verification text below; else the step's message, or its outcome without one, then `; {faults}` if a fault was detected); `INTERNAL_ERROR` names the exception type and run id. If any `StopMove` failed during the task, the message ends with `operator_messages.STOP_MOVE_WARNING`. How transports show them is in [running.md](../../docs/running.md).

## Context layout

Every request is built from fixed slots. No conversation is carried over; each request has exactly one user message.

| Order | Slot | Where | Changes |
|---|---|---|---|
| 1 | Output contract | `tools`: the `submit_plan` definition | never, for a given config |
| 2 | System text | `system[0]` | never, for a given config |
| 3 | Skill catalog | `system[1]` = `"## Skills\n" + catalog` | never, for a given config |
| 4 | Previous task | user message | between tasks |
| 5 | Robot | user message | after steps |
| 6 | Task | user message | never within a task |
| 7 | Budget | user message | after steps and calls |
| 8 | Executed so far | user message | after steps |
| 9 | Remaining plan | user message | after plans |
| 10 | Notice | user message | per call |
| 11 | Rejection | user message | schema retry only |

Slots 1–3 come from the `PromptSurface` (built once per process by `context.build_prompt_surface`); `go2 catalog` prints them exactly. The catalog is generated from the registry ([skills.md](../../skills/docs/skills.md#catalog-and-registry-hash)).

`registry._render_skill` renders each skill the same way: a `name: description` line, one `  - param (...)` line per parameter (or `  - no parameters`), then one `  Heading: text` line per `SKILL.md` body section in the parsed order ([contract.md](../../contract/docs/contract.md#skillmd-body)). A multi-line section text keeps its line breaks, with each continuation line indented four spaces. The dispatcher iterates the parsed sections and never names the headings. The current catalog is `dispatcher/tests/golden/catalog.txt`.

### System text

`prompts.SYSTEM_TEMPLATE`, with `{horizon}` = `loop.planning_horizon`. It explains the loop (independent calls, a new plan replaces the old one) and the plan rules, including that a message which is not a robot task (a greeting, small talk, a general question) ends `DONE` with no steps and a one-sentence reply that says what the robot can do, when to ask instead of abort (`ASK` when the task is ambiguous and the robot state and the results so far cannot settle it, with one question in `message`; `ABORT` when the task cannot or should not be done), and how to use the obstacle distances in the Robot section: they were measured just now, after every step under "Executed so far", so those steps must not be subtracted again, while later steps of the new plan must account for its own earlier moves (a turn swaps the directions, a walk shortens the distance ahead) or replan with `replan_after` to get new ones, the nearest sensor return rather than proof of a clear path, blind to glass, thin and low objects, silent on what the object is, and not a safety stop; no distance is given for behind the robot, which does not mean the way behind is clear; a walk may not go farther than the distance in its direction minus 0.3 m (*tunable*), and for a backward walk that is the distance now behind, if known from the plan's earlier turns; a task that needs more gets a shorter walk with a reason in `message`, `ABORT`, or `ASK`. It also describes `watch` and `stop_on` (looked for once after each ok `turn` and `walk`, shown under the step, a seen `stop_on` class ends the plan and drops the rest, at most `{max_watch}` = `MAX_WATCH_CLASSES` classes with `stop_on` first) and asks for several turns or walks with a watch rather than a `detect_object` step after each move; exact text in `dispatcher/tests/golden/fixed_texts.txt`, or run `go2 catalog`.

### User message

Always all seven sections, in this order, separated by one blank line, no trailing newline. An empty section shows a placeholder (`(none)` or `(nothing yet)`), so the shape never changes.

```
## Previous task
## Robot
## Task
## Budget
## Executed so far
## Remaining plan
## Notice
```

- **Previous task:** the last finished task in this process, or `(none)` (also after a restart):
  ```
  Task: {task}
  Outcome: {outcome code}
  Message: {operator message}
  Last step: {last dispatched step, rendered without its number, or (none)}
  ```
  After a task that ended `ASKED`, this is how the model reads the operator's answer: the section shows the original task text, `Outcome: ASKED` and `Message: Question: {the question}`.
- **Robot:** two lines from the task's last known robot state:
  ```
  Posture: standing | sitting | unknown
  Obstacles (m): front {d}, left {d}, right {d}
  ```
  `{d}` is `RobotState.obstacle_m` for that direction, rounded to 2 decimals and printed with `:g`, or `no reading` when that direction is null. When the state is unknown or its `obstacle_m` is null, the second line is `Obstacles (m): unavailable`, and with no state the posture is `unknown`. `range_info_raw` and the other state fields never appear. The dispatcher keeps the last known `RobotState` per task. Before the task's first planning call it reads a fresh state through the robot service ([running.md](../../docs/running.md#robot-service)); if that read fails (the service cannot be started or reached, has had no message, or reports the link down), the dispatcher sends `StopMove` (reason `state_unavailable`) and the task ends `STATE_UNAVAILABLE` before any planning call, with the reason in `task_start.state_error` ([run-log.md](run-log.md#task_start)). After every dispatched step it takes the step's `state_after`; if there is none, the following stop's `state_after`; if there is none and the step was killed (`timeout`, `interrupted`), the state becomes unknown; otherwise it is unchanged. A dispatcher `StopMove` at task end also updates it. No state carries over between tasks. A stop during the task-start read is honoured: the task is already running for `request_stop`, so the operator gets the normal stop reply, and the task ends before any planning call: `STOPPED` after a successful read, `STATE_UNAVAILABLE` after a failed one, each after a `StopMove`. So the first plan of a task sees the robot as it is at task start, and every replanning round sees the latest `state_after`. How posture and obstacle distances are derived from state: [robot.md](../../services/robot/docs/robot.md).
- **Task:** the operator's text, trimmed, never rewritten.
- **Budget:**
  ```
  Travel: {used} of {max} m used
  Rotation: {used} of {max} deg used
  Failures: {failures} of {max_failures}
  Model calls: {calls made before this request} of {max_llm_calls}
  ```
  Numbers are rounded to 2 decimals and printed with `:g`.
- **Executed so far:** one line per recorded step, or `(nothing yet)`:
  ```
  {index}. {skill}({params}) -> ok{: k=v, ... for the skill's context_observations}
  {index}. {skill}({params}) -> {outcome}: {error_message}
  - rejected before running: {skill}({params}) -> {outcome}: {error_message}
  ```
  An `ok` step with verdict `failed` gets `; verification failed: {reasons}` after the first form. `{reasons}` are the detected faults, joined with `, ` (`prompts.FAULT_TEXTS`: `the robot fell`, `the robot is in a fault mode`, `the robot rejected the command`), or, when the goal check failed with no fault, one text per measured key that failed, joined with `, ` and in key order: `moved {moved} m of {expected} m` for `position_delta` (`prompts.POSITION_DELTA_MISSED`, metres to 2 decimals) and `turned {turned} deg of {expected} deg` for `yaw_delta` (`prompts.YAW_DELTA_MISSED`, whole degrees), for example `3. walk(direction=forward, distance_m=1) -> ok; verification failed: moved 0.42 m of 1.00 m`. `{turned}` is the yaw change in the requested direction, negative when the robot turned the other way; since yaw is sampled once before and once after, it is taken modulo 360 in the range centred on half the requested angle (a 90° request reads from -135 to 225). A failed key with no measurement (`posture`, `mode`, `self_reported`) gives `the step did not reach its goal` (`prompts.GOAL_NOT_REACHED`), used only when no measured key failed. The measured values are logged as `step_result.goal_misses` ([run-log.md](run-log.md#step_result)). A step with another outcome has no verdict: after the second form it gets `; {faults}` (the same fault texts) only when a fault was detected, for example `-> error: Move returned 3104; the robot rejected the command`, and nothing otherwise. The other verdicts are not shown. Both come from `context.fault_note`. The observed state after the step is the Robot section.
  A watched step gets one more line right under it (`context.watch_line`; not in the Previous task's last step): `   watch: {items}`, the items joined with `; ` in watch-set order, each `{class} {angle}° {distance} m` when seen, `{class} {angle}° no distance` when seen with a null `distance_m`, or `{class} not seen`; angle and distance are rounded to 2 decimals and printed with `:g` (angle positive left, as `detect_object`'s `angle_deg`). On a watch error the line is `   watch: unavailable`. Example: `   watch: chair 12° 1.8 m; person not seen`. The line belongs to its step for the history cut.
  Params are `name=value` in frontmatter order (undeclared ones after, in received order), strings unquoted, numbers with `:g`, booleans `true` / `false`. Error messages are one line of at most 200 characters (cut to 199 + `…`). Stderr, tracebacks and raw stdout never appear. Rejected steps use the `-` form because they did not run.
- **Remaining plan:** steps of the latest plan that did not run, as `{position in plan}. {skill}({raw params}) [pending]` after a checkpoint or `[abandoned]` after a failure or rejection; otherwise `(none)`.
- **Notice:** see [return reasons](#return-reasons).

**History cut.** If more than `loop.context_history_k` (K, default 10, *tunable*) steps have been recorded, Executed so far starts with `({n} earlier entries omitted)` and shows the last K. Nothing is summarised. The operator's outcome text is cut separately ([running.md](../../docs/running.md#outcome-text)).

**Rejection section** (schema retry only): the user message rebuilt for the retry (the original one with the model-call count raised by the rejected call), plus `"\n\n"`, `prompts.REJECTION_HEADER`, one line per validation error, and `prompts.REJECTION_FOOTER`.

A failed step is still charged to the motion budget: the budget is charged at dispatch ([safety.md](../../docs/safety.md#motion-budget)). Exact user messages for each case are the golden files `dispatcher/tests/golden/context_*.txt` ([testing.md](../../tests/docs/testing.md)).

## Design decisions

- **The plan is returned through one tool, `submit_plan`, whose input is the plan object.** The plan is first-class: it can be validated, logged, counted and inspected, and every call has one output contract. Rejected: a generic tool-use loop, where the plan exists only implicitly in a sequence of calls ([architecture.md](../../docs/architecture.md#why-a-purpose-built-dispatcher)).
- **An up-front plan with model-chosen checkpoints.** The advisor's complaint about the inherited system was that the LLM guided the robot step by step, which was slow; he asked for a plan with explicit stop-and-report points. `replan_after` is the checkpoint the model chooses inside a plan; the horizon is a cap the dispatcher imposes. They are different things: without `replan_after` a plan is all-or-nothing. Horizon values 1 / k / large give one-step / batch / full-plan behaviour on one code path ([project.md](../../docs/project.md)).
- **Plans longer than the horizon are rejected, never truncated.** Truncation would silently run a plan the model never made and corrupt the logged data. The rejection rate is monitored ([llm.md](llm.md#horizon-rejection)).
- **The whole plan is pre-checked before any step runs** (bounds on all steps, motion budget on the steps to run). A plan either runs within limits or does not start; no partial motion happens because of a later bad step.
- **Failures are skill error, timeout, malformed output, bounds rejection, motion-budget rejection and a failed verdict on an `ok` step.** This follows the advisor's definition of failure (skill error, bounds rejection, timeout); motion-budget rejections are treated like bounds rejections, and the failed verdict is the escalation decision below. Checkpoints and completed plans never count. The failure budget counts failures only.
- **A separate cap on LLM calls per task** stops endless *successful* loops, which the failure budget cannot catch. The return reason is logged on every call; without it, horizon 1 would look like constant replanning.
- **A message that is not a robot task ends `DONE` with no steps and a one-sentence reply that says what the robot can do.** One fixed line in the system text makes this part of the contract instead of leaving it to the model. In run-log analysis, `DONE` with 0 steps is only a candidate filter for these messages: a real task that is already satisfied also ends that way, so check the task text too. Rejected: `ABORT`, which would count chit-chat as a failed task; a keyword filter in the bot, which is fragile and would split the decision between transport and planner.
- **Budget exhaustion has its own outcomes** (`FAILURE_BUDGET_EXHAUSTED`, `CALL_BUDGET_EXHAUSTED`) with fixed messages, never `ABORTED`, so the dispatcher ending a task is never confused with the model giving up.
- **The system text and tool schema still ask for a `DONE` message, but the validator tolerates its absence.** A missing or blank `DONE` message gives the operator `operator_messages.DONE_DEFAULT_MESSAGE`, and the previous-task slot shows that same operator text, as it does for every outcome. A completed task should not cost a schema retry or end `LLM_INVALID` over a missing summary. The prompt surface is unchanged on purpose, so the registry hash stays the same; the logged `plan` record keeps the raw `message` (null or blank), so a default can be told from a model-written text. Rejected: making `message` optional for `DONE` in the system text and schema (changes the hash and invites empty `DONE`s), and keeping the check strict. `ABORT` and `ASK` stay strict: the `ABORT` message carries the reason, the `ASK` message the clarifying question.
- **Ambiguous instructions ("go to the chair" with two chairs) get the plan status `ASK` with one clarifying question in `message`.** `ABORT` is left for tasks that cannot or should not be done, so a question is never reported to the operator as a refusal.
- **`ASK` ends the task; the operator's answer is a new task** (user decision). The Previous task slot already carries the last task's text, outcome and operator message, so the answer is read against the original task and the question with no new state. The loop keeps one shape (every task ends, nothing waits), the task time limit and budgets keep their meaning, and a question nobody answers costs nothing. Rejected: the same task waits for the answer, which needs a waiting state in the loop, a wait timeout and a second operator input path, and would put the operator's thinking time into the task duration.
- **A task that ends with `ASK` has its own outcome, `ASKED`** (user decision), so the study can count clarifying questions directly from `index.jsonl`. Rejected: reusing `ABORTED`, where questions and refusals could only be told apart by reading each message.
- **`ASK` is valid in any plan, also on a replan after steps ran, with no steps and a non-blank `message`** (user decision). An ambiguity can appear only after the robot has looked (two chairs found by `detect_object`), and the rule is the same as for `ABORT`, so validation and the loop treat both alike; a question without text would give the operator nothing to answer. Rejected: `ASK` only in the first plan, which would force such a task to guess or to `ABORT`.
- **Fixed slots, not a conversation.** Context size depends only on the current task, which keeps token and latency figures comparable across conditions. Rejected: carrying a conversation, and compaction (OpenClaw's context grows with the session and sits outside experimental control, which is part of why it was replaced: [architecture.md](../../docs/architecture.md#why-a-purpose-built-dispatcher)).
- **Body sections render as indented `Heading: text` lines after the parameters, with no dash.** The dash marks parameters, so the two kinds stay apart; every skill gets the same four lines, so catalogs of different granularity differ only in content. Continuation lines are indented rather than joined, so section text reaches the model verbatim. Rejected: Markdown `###` sub-headings per skill, which roughly double the catalog's line count for the same content.
- **Static content first** (tools, system text, catalog), so the whole static part is one cacheable prefix.
- **The static slots are prompt-cached on Anthropic; the user message is not** ([llm.md](llm.md#design-decisions)). Cached tokens are reported separately, and cache behaviour can differ between skill sets of different sizes, so comparisons between granularity conditions use the uncached-equivalent input, not `input_tokens` alone ([run-log.md](run-log.md#computing-the-study-metrics)).
- **Executed-steps history keeps the last K entries plus an "n earlier entries omitted" line**, with no model summarisation. The count line tells the model that history was cut; summarisation would add an uncontrolled LLM step.
- **After a failure, leftover steps are shown as `[abandoned]`, not cleared**, so the model does not have to re-derive them blind.
- **Notices are fixed texts that tell the model directly what to do** ("failure f of N … revise or ABORT"). Directive text steers behaviour, so the wording must be identical across experimental conditions. The current wording is a draft to be frozen before experiments ([roadmap.md](../../docs/roadmap.md#open-questions)).
- **A previous-task slot carries continuity between messages** (the robot remembers its posture). Posture and obstacle distances are stated from sampled state, never inferred from the last skill, because a skill can fail or be killed mid-motion.
- **Each task's first plan requires a fresh state read at task start; a failed read ends the task `STATE_UNAVAILABLE` before any LLM call.** Between tasks the robot can be moved by hand or by remote, and the obstacle distances the model plans walks against go stale; the previous task's last state can be minutes old. A read through the robot service is a socket round trip to a message already in memory, so it costs nothing next to an LLM call. Replanning rounds keep the latest `state_after`, which is already fresh. The read takes the latest message, not the first one after the request: at the assumed 50 Hz it is at most tens of ms old, and its age is logged. `STATE_UNAVAILABLE` is its own outcome because neither the model (`LLM_ERROR`) nor a dispatcher bug (`INTERNAL_ERROR`) caused it. Rejected: carrying the state over between tasks with no read (stale first plans); falling back to the carried-over state when the read fails, because the skills sample `state_before` and `state_after` through the same service, so every step would then fail its state read too, and planning on minutes-old obstacle distances is what the fresh read exists to prevent.
- **Verification has two separate components, fault detection and goal verification, combined into one verdict.** Fault detection is universal (fallen, faulted `mode`, command rejected) and needs no knowledge of the step, so it covers every skill, including those with nothing to measure; goal verification needs a per-skill expectation and a measurement, so it lives with the skill's `expect`. A detected fault forces `failed` whatever the goal check says (a fallen robot reads `sitting` under the posture rule). Four verdicts, not two, so that "could not check" (`unavailable`) and "nothing to measure" (`unverified`) are never reported as "worked". Rejected: one per-skill check that also looks for faults, which would repeat the fault rules in every expectation. Conceptual basis: DoReMi ([references.md](../../docs/references.md)).
- **A missing `position` on either sample makes `position_delta` `unavailable`, as a missing `imu_rpy` does for `yaw_delta`.** The skill declared something to measure and the measurement is missing, which is "could not check", not "nothing to measure". Rejected: `unverified`, which would mix steps with a declared but unmeasured goal into the count of skills with no `expect`; `failed`, which would replan on missing odometry rather than on evidence the robot did not move.
- **Only a step with outcome `ok` gets goal verification and a verdict; a step with any other outcome gets fault detection only, and `verification` is `null`.** The skill already reported the failure, so a goal check adds nothing: it would repeat the failure as a second finding (`failed` for a `sit` that returned an error) and put a verdict where nothing was verified. Faults still matter there, because the model sees only the derived posture and `obstacle_m`, and a robot that fell during a failed step reads `sitting`. `interrupted` steps follow the same rule; they end the task, so their faults never reach the model; the run log, the CLI trace and the Telegram step list show them. Rejected: `unverified` for such steps, which means "the skill declares nothing to measure" and would mix failed steps into the count of skills with no `expect`; keeping the full verdict, which made `failed` on an `error` step redundant and showed the model "did not reach its goal" beside the error.
- **A `failed` verdict on an `ok` step is a failure: the rest of the plan is abandoned and the model is called again.** This is the stop-and-report behaviour the study is about and the source of the replanning-frequency metric: a step that reported `ok` but did not do what it was for must not be built on. Three choices, each with its rejected alternative. (1) It counts as one failure against `loop.max_failures`, so `FAILURE_BUDGET_EXHAUSTED` bounds a robot that keeps missing its goal like any other failure. Rejected: not counting it, which leaves only the call budget to end such a loop. (2) The replan call reuses return reason `failure`, so replans after a failed verdict and after a failing outcome are one category in the metric, and `step_result.outcome` and `verification` tell them apart. Rejected: a separate return reason, which would split the metric and add a notice text for the same instruction. (3) Every `failed` verdict replans, detected faults included; the model reads the fault and decides whether to recover or return `ABORT`. Rejected: ending the task on a fault with a new outcome, which takes the recovery decision the study observes away from the model. The step outcome is not rewritten, so the log keeps what the skill reported beside what was measured. `unverified` and `unavailable` do not escalate: "could not check" is no evidence of failure.
- **The model reads a failed verdict as fixed words on the step line, and the notice template is unchanged.** The line gets `; verification failed: {reasons}`, with one fixed text per fault, and the notice's `{outcome}` reads `verification failed`. The system text already says a failed step abandons the plan, so it and the registry hash stay the same. A failed step with a detected fault gets the fault texts alone, without `verification failed`, because no verification ran on it. Rejected: fault codes on the line (the model would read internal names).
- **A failed distance or yaw check shows what was measured against what was expected** (user decision), as `moved 0.42 m of 1.00 m` or `turned 61 deg of 90 deg`. A short walk and a walk that did not move at all need different replans (retry the rest, or look for what blocks the robot), and the fixed text gave the model no way to tell them apart. The numbers are in the units of the step's own params, so the model reads them against the call on the same line; yaw uses `deg` like the Budget section. Yaw is shown as degrees in the requested direction rather than as the signed CCW change, so it reads like `angle_deg` and a negative value means the wrong way; it is taken modulo 360 nearest half the requested angle so that an undershoot, an overshoot and a wrong-way turn each read as what happened as long as the error stays under 180° minus half the angle. Faults still take precedence, and keys with nothing measured (`posture`, `mode`, `self_reported`) keep the fixed text. Changing the text made runs before it incomparable with later ones (accepted). Rejected: keeping `the step did not reach its goal` for every miss, which hides how far the step got; the signed CCW change, which makes a right turn read negative when it went the right way; the turn nearest the expected one, which shows a wrong-way turn of 92° on a 90° right turn as 268°.
- **Fault thresholds are module constants, not config.** They are robot facts read by one rule, like the posture-rule bounds, not experiment conditions; the run log's `git_commit` identifies them. Rejected: config keys, which would invite per-run changes to values that must be the same in every condition.
- **Every step reads a fresh state before it is dispatched.** The precondition must be checked against the robot as it is now: between steps the robot can be moved by hand or fall, and a killed or failed step can leave no `state_after`. The read is a socket round trip to a message already in memory. Rejected: reusing the previous step's `state_after`, which can be missing (killed step), is as old as the step's settle time, and misses changes between steps.
- **A failed pre-step read ends the task before the step (fail closed): `ROBOT_SERVICE_LOST` when the service is dead or unreachable, `STATE_UNAVAILABLE` when it answers without a usable state (no message, link down).** Either way the skill's own state samples would fail too and the step would run blind, so it is not dispatched and a `StopMove` is sent. A dead service is a service loss whenever it is found, so it gets the same outcome, fallback stop and `service_lost` marking as a loss during a step, and the study counts all losses in one place; `STATE_UNAVAILABLE` keeps meaning that the robot's state could not be read. Rejected: dispatching the step anyway, or skipping the precondition, which trades the check for motion without state; `STATE_UNAVAILABLE` for a dead service, which hides service losses in the state-read count.
- **The pre-step read never starts a dead service.** One task uses one service process; a restart inside a task would run the rest of the task on a new process with the state stream already ended. Rejected: the task-start behaviour (start once first), which would hide a service loss between steps.
- **A precondition violation ends the task with its own outcome, `PRECONDITION_FAILED`.** The model planned a step the robot cannot take from its observed state; the dispatcher stops before the robot moves, and the outcome carries the observed state. It is not counted as a failure, so it stays apart from skill errors in the study data. Rejected: recording it as a `rejected` step result and calling the model again, which would spend a call on a plan the dispatcher already knows the robot cannot start.
- **Every robot service loss ends the task, with no replan.** The model cannot fix an infrastructure fault, so the call would be wasted spend; ending the task also keeps crashes visible during development and keeps infrastructure noise out of the replan metrics in the study data. The interrupted step still counts as a failure. Rejected: replanning after a confirmed stop and a fresh read (the costs above).
- **The service restarts at the next task's fresh read, not at the loss, and a step never starts it.** The task-start read already starts a dead service and already turns a failed start into `STATE_UNAVAILABLE`, so no other restart path is needed, and one task uses one service process. Rejected: restarting right after the loss (saves about 1 s on the next prompt, adds code and a failure mode between tasks); a step's `arm` starting a dead service (a restart inside a task, with the state stream already ended).
- **A service loss overrides the skill's own reply: the step is `error` with `robot_service_lost`.** A loss makes the skill fail on its own (`robot_unavailable` once the service is killed or stops answering), and whether that reply or the executor's kill lands first is a race; taking the skill's code made the same fault log two codes. The skill's reply is kept in `response`. A kill for another cause (a stop, the step timeout, the time limit or shutdown) still decides, as in [Robot service lost](#robot-service-lost). Rejected: keeping the skill's code when it replied first (ordering decides the logged code), and killing the skill before the service (narrows the race, does not close it).
- **`ROBOT_SERVICE_LOST` is its own outcome, not `STATE_UNAVAILABLE`.** `STATE_UNAVAILABLE` means the task never started planning because the task-start read failed; `ROBOT_SERVICE_LOST` means the control service died during a task that was already moving the robot, which is a safety event the study counts separately (with `stop_move.service_error` saying why). Its detail says whether the fallback stop was confirmed. Rejected: reusing `STATE_UNAVAILABLE` with a detail, which fits only the failed-read case and hides service losses in the task-start failure count.
- **A failed `StopMove` the robot service sent on its own is handled like a failed `stop_sent`: the fallback runs with the service kept, and only a failed fallback ends the task `STOP_FAILED`.** Both mean the service is alive but its sport client's `StopMove` failed, the fallback has its own DDS participant, and one rule (no LLM call without a confirmed stop) then covers every stop whoever sent it. The stop gets its own `reason`, `service_stop_failed`, since no step was killed and no stop was requested. Rejected: ending the task `STOP_FAILED` at once without the fallback, which leaves the robot moving when a fresh process could stop it and makes the two failed-stop paths behave differently.
- **A `STATE_UNAVAILABLE` ending always sends `StopMove`.** With the state unknown the dispatcher cannot confirm the robot is stationary (a previous task's `StopMove` may have failed, and a `Move` that stops arriving is assumed to leave the robot moving), and `StopMove` is harmless on a stationary robot. It runs the normal stop path, whose fresh-process fallback has its own DDS, so it works while the robot service is down. This also covers an operator stop that arrived during the read. Rejected: no `StopMove` because no step ran in the task, which would leave a stop request without a `StopMove`.
- **The model sees per-direction obstacle distances, not only posture.** Without them the model plans walks blind and learns of an obstacle only from a failed or killed step; with them it can shorten a walk, ask, or answer "how far is the wall" from data. Three numbers on one line cost a few tokens and keep the section's shape fixed (`unavailable` instead of a dropped line, so the model is told the data is missing). The guidance sits in the system text, not the Robot section, so it is stated once per request and covered by the registry hash. Rejected: a derived "path clear / blocked" flag, which would hide the sensor's limits behind a yes/no the sensor cannot back.
- **No obstacle distance is given for behind the robot, and the system text says so** (user decision; the field was removed in [contract.md](../../contract/docs/contract.md#design-decisions)). The sensor has no reading there, so whenever distances were known the Obstacles line said `back no reading`. Without that entry the model could take the missing direction as clear, so the system text says that a missing distance does not mean that. The walk margin still covers backward walks: the model carries distances through its plan's own turns, so one can end up behind the robot (after a left turn of 90° the old right distance, after 180° the old front distance), and the margin applies to it. A backward walk with no known distance is not limited by this rule, as before, and that does not mean the way is clear. `backward` stays a valid walk direction with no new limit. Rejected: applying the margin only to forward, left and right walks, which would let a backward walk after a turn go into an obstacle whose distance is known. Rejected: banning backward walks or adding a new limit to them, which would change behaviour, not only remove an empty field.
- **The system text says the distances were measured after every step under "Executed so far", not "before the plan's first step".** The Robot section is the state read at plan time, after the last executed step. The earlier wording was read as the first step under "Executed so far": on a replan after a 0.55 m walk, the model subtracted that walk from the fresh front distance a second time and returned `ABORT`. Tying the measurement to the executed steps, with an explicit "do not subtract those steps again", removes that reading; the instruction to account for the new plan's own earlier moves stays. Rejected: annotating the Robot section with its read time, which adds a per-call line and still leaves the model to relate that time to the steps.
- **A fixed walk margin (distance minus 0.3 m, *tunable*) instead of trusting the raw value.** The value is the nearest return in a direction, the walk stops on an odometry estimate that has error and coasts a little past its stop, and the body has length, so walking the full reported distance would end at or in the obstacle. A fixed rule in the system text gives the same behaviour across models and conditions. Shortfalls use the existing statuses (shorter walk with a reason, `ABORT` with an explanation, or `ASK` with a question for the operator) rather than a new one. The margin is not a safety mechanism; the motion budget, StopMove and the operator remain that ([safety.md](../../docs/safety.md)).
- **`range_info_raw` and the rest of the state stay log-only.** The raw lidar point is in sensor axes that `obstacle_m` already resolves into per-direction distances; showing both would let the model second-guess the conversion and spend tokens on numbers it cannot interpret. The full state is in `state_before` / `state_after` of every step for analysis ([run-log.md](run-log.md)).
- **Nothing enters the context that the dispatcher did not shape.** No stderr, tracebacks, raw stdout or provider error text; every problem reaches the model as one short line. This keeps the context bounded and identical in form across conditions.
- **Step bounds know only `number`, `string` and `enum`.** No skill declared an `integer` param, and its extra rule (integral floats converted to int) was untested surface in both the registry and the bounds check, so it was dropped. A skill that needs whole numbers declares `number` and rounds or rejects in its own code. Rejected: keeping `integer` for future skills; it can be added back with its first user.
- **Plan validation runs in the loop, not in the planner.** A `PlannerClient` returns the reply unvalidated (`LLMResult.tool_calls`, every tool call in order, empty without one), and the loop runs `planning.validation.check_reply` on its tool calls and cut-off flag. Every planner (the Anthropic client, the test planner, a future provider) then gets the same checks without repeating them, and the planner needs no horizon. Rejected: validating inside each planner adapter, which every adapter had to copy.
- **The plan contract is the `planning/` package, separate from the provider clients in `llm/`.** The plan model, the tool schema, validation, bounds, budget and verification define what a plan is and when it may run; the clients only send a request and return the raw reply. `planning` imports `contract`, `registry`, `prompts` and `models`, never `llm`, `context`, the run log, the executor or a transport, so the contract can be read and tested without a provider, and a new provider touches none of it. `check_reply` therefore takes the tool calls (`ToolCall`, in `models.py` so neither side imports the other) and a cut-off flag rather than an `LLMResult`; the loop is the one place that gets a reply from a planner and checks it. Rejected: one `llm` module for both, which mixed the study's plan contract with HTTP, retries and lazy SDK imports.
- **`PlanStatus` is the single source of the plan statuses.** `Plan.status` is typed with it and the `submit_plan` enum is `list(get_args(PlanStatus))`, so a status cannot be added to one and not the other; a unit test ties the two. The rest of the schema stays a hand-written dict, so key and enum order, and with them the registry hash, are unchanged. Rejected: generating the schema with `Plan.model_json_schema()`, which adds titles and reorders keys.
- **Fixed texts live in three modules, split by audience.** `prompts.py` holds every fixed wording the model reads and nothing else: the system text, user-message sections, notices, the rejection section, plan-validation errors, step-bounds errors, the malformed-response and step-kill messages, the not-dispatched prefix, and the verification and fault texts. `operator_messages.py` holds the operator's text for each task outcome (`OPERATOR_MESSAGES`, `operator_message`, `OutcomeFacts`, `DONE_DEFAULT_MESSAGE`, `STOP_MOVE_WARNING`, `SERVICE_LOST_*`). The model reads these too, in the next task's Previous task section, so they fall under the same comparability rule as `prompts.py`. `transports/texts.py` holds the CLI and Telegram texts the model never reads: replies, the stop acknowledgement (one `STOPPING` text for Telegram and the CLI), `help_text`, the Telegram outcome text with its step-count and omitted-lines lines, `STEP_REASON*` and `PROGRESS_*`. `fixed_texts.txt` renders all three, model texts first. `prompts.py` imports nothing from `models`, so `models.py` takes the kill messages from it one way; `operator_messages.py` imports `models` and `context.fault_note` at run time, and `fault_note` (the step-line note built from the verification and fault texts) is in `context.py` with the rest of step rendering. `MOTION_BUDGET_MESSAGE` is in `prompts.py` like the other model texts; `planning/budget.py` fills it. Pure layout stays with its renderer (`N. call -> outcome: message`, `[pending]`, `{loc}: {msg}`, `{outcome}: {message}`), as does the `submit_plan` tool schema in `planning/schema.py`, which is covered by the registry hash. Console diagnostics and start-up or usage errors (`Config error:`, the lock message, missing API key or token, run-log write failures, `go2 catalog` headers, the batch `Task {i}:` line) stay in their modules: they are not study inputs. Only an edit to `prompts.py` can change the registry hash, and it is the only text module exempt from `E501`. Rejected: one module for all texts, which mixes texts the model reads with transport texts it never sees and needs a type-checking-only import of `models` to type the operator functions; moving every string, diagnostics included, which would bury the texts that matter for comparability among ones that do not.
- **Operator-message arguments are chosen in `operator_messages.py`.** The loop hands `operator_messages.operator_message` one typed `OutcomeFacts` (run id, limits, failure count, last failure, the model's message, LLM error detail, exception type), and `operator_messages.py` picks the values each template needs, next to the templates themselves. Rejected: typed fields on `TaskOutcome`, which would put formatting inputs (config limits, error detail) into the result every transport receives.
- **A task end is raised, not returned.** Each ending inside the loop raises `_TaskEnded` carrying an `_Ending` (how the task ended), after `StopMove` where one is due, and `run_task` handles it once by passing the `_Ending` whole to `_end`. The loop methods then return plain values (`LLMResult`, `Plan`, `Feedback`, `StepResult`) and no caller checks for an outcome. Rejected: typed result objects, which keep every propagation check (Python has no `?` operator); a context-manager task scope whose exit calls `_end`, which conflicts with the `INTERNAL_ERROR` handling and hides the `StopMove`-then-`_end` order; calling `_end` at the raise site, which would write a second `task_end` if anything raised afterwards.
- **The context input is filled from its source struct by field name.** `ContextInput` takes every field `_Task` holds under the same name; only the remaining fields are listed. A field added to both sides needs no copy line. Rejected: one shared struct, which would mix per-task mutable state with the frozen snapshot the renderer reads. The step result is built from the `ExecResult` field by field and holds its `ProcessRun` whole ([run-log.md](run-log.md#design-decisions)).
- **Plans can watch for COCO classes after each `turn` and `walk`, and `stop_on` ends the plan early** (user decision). In real-robot logs 60 of 75 `PLAN` replies had 1–2 steps (`turn` + `detect_object` 28, `walk` + `detect_object` 14, `detect_object` alone 9): each replan costs about 2.8 s, most tasks opened with a detect-only plan that delayed the first motion, and long runs lost early steps to the history cut. A watch lets one plan search or approach over several moves, which fixes this with longer plans instead of a larger `context_history_k`. The system text says so in one line. Rejected: (1) hidden `detect_object` subprocess steps after each move, which cost one process and one frame per class per step and need special cases in step numbering, verdicts and failures; (2) watching during a walk and stopping mid-motion, which needs skill and robot-service support; add it if logs show the robot passing targets between steps.
- **The dispatcher calls the vision service itself, one `detect_many` request per watch.** All classes are answered from one frame in one round trip, with no skill process, and the result is part of the step rather than a step of its own, so step indices, verdicts, failures and the catalog are unchanged; `detect_object` stays a separate skill. The service is started and awaited exactly as for a `uses_vision` step.
- **A watch error shows `watch: unavailable` and is not a failure.** The step itself did what it was for; a camera fault must not abandon a motion plan or use the failure budget. The model sees that it learned nothing and can plan a `detect_object` step. The error is logged in `watch_error`.
- **The watch uses no budget but its time counts against the task time limit.** It is not a step, a call or motion, so no counter changes; it is wall clock the task spends, so the time limit covers it like the vision ready wait of a `uses_vision` step.
- **A `stop_on` hit drops the rest of the plan without listing it, under its own return reason `watch_hit`.** The rest was planned for "not found yet"; listing it as `[pending]` would invite running it unchanged. Its own reason keeps these replans apart from checkpoints and failures in the study data. The notice names the step and the class, so the model knows where the robot is relative to the plan.
- **The watch set is cut to `MAX_WATCH_CLASSES` (5, *tunable*), `stop_on` first, never rejected** (user decision). A plan should not cost a schema retry over a long list; `stop_on` classes change the loop, so they keep their place before `watch`. The cut is logged as `plan.watch_dropped` for analysis and not told to the model. Rejected: a schema retry for too many classes, and a `maxItems` that would reject the plan.
- **Unknown watch classes get a schema retry with suggestions; names are lowercased first.** A misspelt class would otherwise never be seen and the plan would silently never stop; the suggestions are the same as `detect_object`'s for an unknown target. Case is not a meaningful difference, so it is normalised like `status`.
