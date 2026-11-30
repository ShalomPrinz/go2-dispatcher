# Roadmap

What comes next. When an item here is resolved, move the result into the owning document (as a fact or a design decision) and delete it from this page.

## v2 plan

Agreed direction with the advisor. The study's experiments run only after v2 is implemented ([project.md](project.md#study-design)).

### Verification layer

Implemented: every dispatched step gets fault detection, a step with outcome `ok` also gets goal verification and a verdict, a `failed` verdict abandons the rest of the plan and calls the model again, and a step whose precondition is not met is not dispatched ([loop-and-context.md](../dispatcher/docs/loop-and-context.md#verification)). Conceptual basis: DoReMi ([references.md](references.md)). Still pending:

- **`walk` accuracy on the robot.** `walk` is closed loop on the robot's own position estimate (`rt/sportmodestate`, a single estimator with no independent cross-check) and declares a `position_delta` expectation ([skills.md](../skills/docs/skills.md), [service.md](../services/robot/docs/service.md)). On the robot (2026-11-26) 18 walks ended 0.01-0.04 m short of the target by the estimator itself ([robot.md](../services/robot/docs/robot.md#motion)); the stop margin and tolerance are *unverified* against the floor and the cap is not separately checked; a geofence on the same estimate is still to be decided. Keep this distinction: the robot's **own measurement-based estimator** is acceptable as a verification source; **dead reckoning from commanded velocity** is not. Owner: supervised robot walk runs (distance error against the 0.15 m tolerance), then skills-dev and robot-dev.
- **Fault thresholds on the robot.** `FALLEN_TILT_RAD` and `FAULT_MODES` are assumed signatures (*unverified*); the first fall in a run log, or Unitree's documentation of `mode`, settles them ([robot.md](../services/robot/docs/robot.md#open-robot-side-questions), checklist item 9).

### Seams already in v1

Kept on purpose; do not remove them as dead code.

- `state_before` / `state_after` on every skill response and `state_after` on every `StopMove`, including the robot's own `position` estimate when published.
- Typed `expect` and `requires` keys in `SKILL.md` frontmatter, declared for every v1 skill and not rendered into the catalog; the dispatcher evaluates them for verdicts and preconditions ([contract.md](../contract/docs/contract.md#expectations-and-preconditions)).
- A single posture rule, `derive_posture()` in `services/robot/backends/real.py`.
- Stub robot faults (`fallen`, `stuck`, `rejected`) with the real sample's fields, which the fault-detection tests use ([service.md](../services/robot/docs/service.md#robot-faults)).
- `skills.dir` is configurable, so other granularity tiers can be loaded.

## Future ideas

Not scheduled.

- **Further granularity tiers** (medium, composite) as separate skill folders selected with `skills.dir`. This is the main study's manipulated variable, so it is needed before the participant study.
- **Forward messages received during a run to the LLM.** Decide between letting the model update the plan in place (the dispatcher would need to support replacing a running plan) and limiting it to classifying the message as a stop or replying to the sender with text. In v1 only the stop word is recognised during a task; other messages get a busy reply.
- **Previous-task context across processes.** A clarifying question asked by `go2 run` cannot be answered by a second `go2 run`: the previous-task context lives in the dispatcher process, so only the Telegram bot and one `batch` file carry the original task and the question to the answer ([running.md](running.md#commands-and-replies), [loop-and-context.md](../dispatcher/docs/loop-and-context.md#user-message)). Resolve by persisting the last task summary under `log.dir` and loading it at start; add it when operators use `go2 run` for ambiguous tasks.
- **Geofence**, if the odometry is accurate enough (see odometry above). At every session start the dispatcher records the start pose, and the fence is defined relative to it. Two limits:
  - The fence is relative to the start pose, not to the room. A fence around fixed obstacles needs the robot started from a known spot.
  - A robot reboot mid-session resets the odometry origin, so the start pose must be recorded again.
- **Continuous monitoring during a skill**: a watchdog that can abort mid-motion rather than only between steps.
- **Independent batch tasks.** `batch` carries the previous task and posture across lines; experiments may need a reset per task (for example an `--independent` flag).
- **Claude Code guard hooks** for the real backend: a fail-closed PreToolUse `Bash` hook blocking `--backend real` / `--run-robot` (permission patterns miss `sh -c` and path prefixes) and an `Edit|Write` hook blocking `backend = "real"` in tracked config ([safety.md](safety.md#design-decisions)).
- **Less thinking than `between_tools`**: if Claude at `between_tools` (already the lowest setting Sonnet 5.5 accepts) measures too slow, the options are a model that accepts thinking disabled, or a lower `max_tokens` cap. Either changes the request, so it needs an API check and a measurement-comparability check ([llm.md](../dispatcher/docs/llm.md)).
- **Start moving before the full plan arrives**: for example, run the first step while the rest of the plan is still being generated, when it is clear from the start that the robot must walk. This would change the loop and the plan-validation contract ([loop-and-context.md](../dispatcher/docs/loop-and-context.md)).
- **Long-term memory across sessions**, for example remembering a person's name. Today everything is per task and session, apart from the run logs; whether this is in the project's scope is not decided.

## Open questions

| Question | Current v1 behaviour | Resolved by |
|---|---|---|
| Participant protocol: number of participants, session procedure, consent and ethics approval, participant safety around the robot beyond the [supervised-operation rules](safety.md#supervised-operation-rules). | Not designed | Experiment design with the advisor |
| Task set: which tasks participants give, and whether each can run on both systems (the OpenClaw-baseline assumption, [project.md](project.md#openclaw-as-a-system-level-baseline)). Wait steps ([candidate tasks](project.md#preparing-the-openclaw-2-comparison)) need a skill on both systems; `skills/` has none today. | Not designed | Experiment design with the advisor |
| How subjective trust and interaction quality are measured (questionnaire or other instrument). Dispatcher load is computed from the run log ([run-log.md](../dispatcher/docs/run-log.md#computing-the-study-metrics)). | Not designed | Experiment design with the advisor |
| How are skill granularity and planning horizon crossed in the experiment? | — | Experiment design with the advisor |
| Does the OpenClaw baseline run under one granularity condition or all of them? | — | Experiment design (task set) |
| `max_llm_calls` per horizon condition. At horizon 1 long tasks may hit the cap, so `CALL_BUDGET_EXHAUSTED` rates partly reflect the cap. | One value for all conditions, logged per task | Experiment design |
| Final wording of the system text, notices and operator messages. It must be identical across conditions, because directive text steers behaviour. | Current texts in `prompts.py` (system text, notices) and `operator_messages.py` (operator messages) ([loop-and-context.md](../dispatcher/docs/loop-and-context.md)) | Freeze before experiments |
| Is the horizon-rejection rate acceptable, or should long plans be handled differently? | Rejected, never truncated; rate logged ([llm.md](../dispatcher/docs/llm.md)) | Inspect the rate of `plan_invalid` with `rejection_kind == "horizon"` from runs |
| Jev (a "TypeSafe AI" decision model) as an alternative LLM layer? The planner only needs decision making plus quantified parameters (for example "walk 3"). | Under consideration, not decided | Advisor and student |
| Is the shortfall of open-loop motion a constant lead time or a gain? `LEAD_S` still drives the open-loop fallback of both `walk` and `turn`. Its calibration is all at `turn` 90° and `walk` 1 m. A session 1 probe saw open-loop walks cover about 70% at 0.3 m/s and 74% at 0.4 m/s commanded; the `go2` walks and turns of 2026-11-26 do not test the fallback. | Fixed `LEAD_S` (walk 1.1 s, turn 0.2 s) when the position or yaw is stale or missing ([robot.md](../services/robot/docs/robot.md#motion)) | User, with supervised open-loop runs at other angles and distances (e.g. 45° and 180°, 0.3 m and 2 m); then robot-dev |
| Should `walk` correct its heading? In 18 walks on the robot (2026-11-26, own estimator) the heading changed by 0° to +9°, always leftward or zero. | No heading correction ([robot.md](../services/robot/docs/robot.md#motion)) | User, after the tape measurements (checklist item 2: final heading and sideways drift) |
| **Safety.** Some walks were longer than the obstacle reading in their direction just before them, against the prompt rule walk ≤ distance − 0.3 m, which nothing enforces. Examples from 2026-11-26: task `20261126T135132`, walk 1.5 m with front 0.9 m; `20261126T135333`, walk 1.8 m with front 1.7 m; `20261126T135953`, left walk 0.8 m with left 0.35 m. In the by-hand control run of checklist item 13, front read 0.4 m just before a 3 m walk. Unknown: whether the robot hit or neared anything or steered around it, whether its built-in obstacle avoidance was on (on by default, [robot facts](../services/robot/docs/robot.md#robot-facts)), and whether the readings were wrong. | The rule is only in the system text ([loop-and-context.md](../dispatcher/docs/loop-and-context.md)); no code limits a walk by `obstacle_m` | User (operator): report what the robot did in these runs and the avoidance state, or reproduce them supervised; then a user decision on enforcement (dispatcher-dev or robot-dev) |
| **Safety.** Does the Go2 stop by itself when `Move` commands stop in other cases (turning, sideways, lost link, process death), and does a fallback `stop_move` halt a robot that is still moving? One forward run (2026-11-26, by eye) stopped by itself about 100 ms after the service was frozen, so the fallback run beside a frozen service does not show what stopped the robot. | Worst case still assumed, stop design unchanged ([safety.md](safety.md#between-kill-and-stopmove)) | User, with supervised runs timed on video or state samples; robot-dev records the results, and any design change needs a user decision |
| Why did a 90° turn on 2026-11-26 not move (`sdk_ret` 0, yaw change 0.04°), and what is `error_code` 1002, seen only around it in that day's `go2` run logs? | Verification marks the step failed and the model replans ([known issues](../services/robot/docs/robot.md#known-issues)) | robot-dev with the low-level contact (Unitree's meaning of `error_code`); user, if it recurs in a supervised run |
| Why do camera requests time out (`GetImageSample returned 3104`; 4 of 86 `detect_object` calls on 2026-11-26, as two back-to-back pairs, about 3.07 s each)? In the probes the errors came in runs of 1 to 5 frames. | 0.5 s grab timeout and one immediate retry, then `camera_unavailable` ([vision.md](../services/vision/docs/vision.md#object-detection)); the cause is open: the robot's video service stalling, machine load, or heat | User, with supervised runs (count the stderr retry lines); then vision-dev |
| Does the 0.5 s grab timeout plus an immediate retry help, or does a failed detect (now under about 2 s, was about 3 s) use up `max_failures` sooner in a long stall? Should the timeout be longer or the retry preceded by a pause? | Timeout 0.5 s and one immediate retry, an inference not yet measured | User's decision, or retry and failure counts from the next supervised run |
| `rt/utlidar/range_info` obstacle distances: what value means "nothing seen" in open space, and why the right side reads about 0.2 m more than the left at the same 0.5 m (sensor offset or placement error). | Values used as-is, no offset correction; a value ≤ 0 or above `RANGE_INFO_MAX_M` (5 m) is `null`; `back` always `null` ([robot.md](../services/robot/docs/robot.md#state-sampling)) | User, with a supervised run: open space, and walls at measured distances left and right |
| Optional: should the `read_state` utility (`go2 state`) also report `obstacle_m` on the real robot? Today only the robot service subscribes to `rt/utlidar/range_info`; the utility would need its own subscription and a wait for one point (about 70 ms plus DDS discovery). | The utility reports `obstacle_m` and `range_info_raw` as `null` on the real backend ([robot.md](../services/robot/docs/robot.md#state-sampling)) | robot-dev, if a user needs the distances from `go2 state` |
| Reduce latency to the 4 s target if Sonnet measures above it. | No latency work (prompt caching is on for cost, its latency effect not measured); `go2 report` measures against the target ([run-log.md](../dispatcher/docs/run-log.md#latency-report-go2-report)) | Student, after the Sonnet measurement |
| How much does prompt caching save in practice? Cache hit rate, cost and latency per call are not measured; the savings in [llm.md](../dispatcher/docs/llm.md#design-decisions) are estimates. | Caching is on; every call logs its cache fields ([run-log.md](../dispatcher/docs/run-log.md#llm_response)) | Student, from the cache fields and latencies of the next live Anthropic runs against the uncached 2026-11-26 calls |
| What input token count should the CLI trace show for Anthropic? It shows `input_tokens` alone, which leaves out cached tokens. | Uncached input only, documented in [running.md](running.md#output); the raw cache fields are logged ([run-log.md](../dispatcher/docs/run-log.md#llm_response)) | User decision, then dispatcher-dev |
| The system text in `prompts.py` names `walk` and `turn` in its obstacle-distance rules, so a skill set with other names still sees those rules. | Kept: changing the system text changes the registry hash, and only the built-in skill set is studied ([loop-and-context.md](../dispatcher/docs/loop-and-context.md)) | dispatcher-dev, with a user decision, when a study needs another skill set |
| Make `SKILL.md` files LLM-facing only, never parsed by the system, and move all data the system reads (entrypoint, declarations, `expect`, `requires`, ...) to a separate metadata file per skill (user request, not designed). | `SKILL.md` frontmatter carries that data and the registry parses it ([contract.md](../contract/docs/contract.md)) | User decision; then contract-dev, skills-dev and dispatcher-dev |
| Close the robot service explicitly when the control connection fails at start-up instead of relying on its orphan watchdog (~2 s after the dispatcher exits). | `app.build_dispatcher` lets the `RobotServiceError` from `Executor.start_robot` propagate without closing the executor; the started service ends through its orphan watchdog ([running.md](running.md#design-decisions)) | dispatcher-dev, as a separate fix with a test |
| Every starting value: budgets, limits, timeouts, parameter ranges, settle waits, posture thresholds. | Marked *tunable* in [configuration.md](configuration.md) and the topic docs | Tune from logs and robot runs |

## Before experiments

The gate for experiments with participants, collected from the sections above. Each item is specified where it is linked.

1. Resolve the [pending human work](#pending-human-work) below (live API check, robot checklist, Python pin, Telegram test, odometry source and accuracy).
2. Implement the [v2 plan](#v2-plan).
3. Build the medium and composite skill tiers ([future ideas](#future-ideas)); decide whether `batch` needs a per-task reset.
4. Run phase one: characterise the system in simulation and from run logs ([project.md](project.md#study-design)); tune the starting values.
5. Settle the experiment-design [open questions](#open-questions) with the advisor: protocol, task set, trust measurement, how granularity and horizon are crossed, OpenClaw conditions, `max_llm_calls` per horizon.
6. Freeze the system text, notices and operator messages; from then on the registry hash must stay fixed within a condition ([skills.md](../skills/docs/skills.md#catalog-and-registry-hash)).

## Pending human work

| Item | Owner / how |
|---|---|
| Odometry accuracy and drift of `SportModeState.position` (the source `walk` uses), and the real turn angle: tape measurements of walks 0.3, 1 and 2 m and turns of 90° and 45° (planned next; so far only the robot's own estimator has judged them). Tunes the `walk` stop margin and `position_delta` tolerance, and decides the geofence. | Supervised robot checklist item 2 in [robot.md](../services/robot/docs/robot.md#supervised-robot-checklist) |
| Live API check of the LLM request parameters (Sonnet 5.5, `between_tools`, auto tool choice). | `ANTHROPIC_API_KEY=... uv run pytest --run-live -s tests/integration/test_live_llm.py` ([testing.md](../tests/docs/testing.md#live-llm-test)) |
| Verify `distance_m` (ground-plane distance from the box bottom) on the robot: pitch stability while standing, lens distortion with objects at 2 m at the left and right image edges, accuracy at measured distances ([vision.md](../services/vision/docs/vision.md#distance)). | Supervised human check; record results in [vision.md](../services/vision/docs/vision.md) |
| Person detection with the person on the left and on the right of the frame (checklist item 4 is not recorded as done). | Supervised human check; record results in [robot.md](../services/robot/docs/robot.md#results) |
| How long `Move` is ignored after `SwitchSet` (needed before any code switches obstacle avoidance; [robot facts](../services/robot/docs/robot.md#robot-facts)). | Supervised probe run; record results in [robot.md](../services/robot/docs/robot.md#robot-facts) |
| Supervised robot checklist, still open: posture thresholds (`body_height` or `mode`, with `rt/lowstate` joint angles recorded as fallback), settle waits (items 3 and 7), step timeout during a walk (item 6), what `Move` does while sitting (item 8), the cable unplug test and `age_ms` through the service (item 11), the time to physical standstill after a warm stop (item 12), and `stand` (item 14). | Supervised run on the robot; record results in [robot.md](../services/robot/docs/robot.md) |
| `mode` after `sit` (unconfirmed; the stub assumes 5) and after `stretch` at rest (0 expected). Decides whether `sit` also expects a `mode`, and the stub's `MODE_SITTING`. | Supervised robot checklist items 7 and 3 in [robot.md](../services/robot/docs/robot.md#supervised-robot-checklist) |
| Pin the Python patch version the real backend runs with (currently `>=3.10,<3.11`). | Lab machine setup ([setup.md](setup.md)) |
| Manual Telegram test on a phone: busy reply and stop. Basic task and reply flow confirmed working. | Operator |
| Choose the onboard computer that runs the whole system on the robot ([architecture.md](architecture.md#design-decisions)) and have it ordered. | The student chooses; the advisor orders through university purchasing |
| Check whether the lab Wi-Fi allows Telegram and the LLM API. The university network is known to block Telegram; a lab hotspot is the stopgap. | The student |
| Set up the [OpenClaw 2 baseline](project.md#preparing-the-openclaw-2-comparison), including per-task session policy, the error and resubmission rules, skills logging their own timing and outcome, and re-measuring compaction on version 2. | The student, after this system runs smoothly on the robot; whether the baseline is tuned and the session policy are confirmed with the advisor |
