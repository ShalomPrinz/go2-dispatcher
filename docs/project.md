# Project

## What this is

A final-year, full-year capstone project at Bar-Ilan University. The lab's Unitree **Go2 EDU** quadruped is controlled in natural language: an operator writes a task in Telegram (or on the CLI), an LLM turns it into a plan of skill calls, and each skill drives the robot through the Unitree SDK over DDS. There is no ROS.

The dispatcher is also a measurement instrument. Every task writes a complete run log ([run-log.md](../dispatcher/docs/run-log.md)) from which tokens, latency and replanning can be computed. That log is the dataset for the study below, so many design choices favour comparable measurements over convenience (see [architecture.md](architecture.md#design-decisions)).

Scope: simulation (a stub backend) for development and phase-one characterisation; the participant study (below) runs on the real robot. The student has computer-science coursework but no hands-on control or RL background, so the design favours simple, inspectable mechanisms over clever ones.

### Predecessor

A previous student, Tamir Ashwal, built a first version (repository `TamirAshwal/Go2`, see [references.md](references.md)). That repository held only four skill scripts (`walk`, `sit`, `stretch`, `detect_object`, about 164 lines in total), a static docs site and a Word file. It had no dispatcher code and no OpenClaw configuration: runtime behaviour came entirely from OpenClaw plus the prose in each `SKILL.md`. His research question (enforcing restrictions at prompt level versus through tool profiles) is retired.

This repository is new, not a fork. Only the skill logic was ported; `walk` was split into `walk` and `turn` (see [skills.md](../skills/docs/skills.md)).

## Research direction

### The advisor's requirements

The advisor's original complaint about the inherited system was that the LLM guided the robot step by step, which made it slow. He asked for the LLM to produce an **up-front plan with explicit stop-and-report points** at which it can replan. The plan contract (`PLAN` / `DONE` / `ABORT` / `ASK`, `replan_after`, the planning horizon) exists because of this; it is specified in [loop-and-context.md](../dispatcher/docs/loop-and-context.md).

He also defined what counts as a failure (skill error, bounds rejection, timeout); the dispatcher's failure budget follows that definition ([loop-and-context.md](../dispatcher/docs/loop-and-context.md)).

**Latency is a comparison dimension in its own right.** A design that plans better but responds much more slowly is a trade-off, not a win, and an operator who waits half a minute after the first prompt gives up. Latency is measured per call kind (first plan, follow-up, replan) from the run log; no target is set yet.

The goal is a paper that proposes the design and tests it. A design that only works is not a result, so the system must reach the comparison: objective measures from run logs and a study with participants.

### Main study

Proposed by the advisor. Participants interact with the Go2 under several **skill-library granularities**: atomic, medium and composite. Measures:

- dispatcher load: tokens, replanning frequency, latency;
- subjective trust and interaction quality.

Motivating paper: **OpenGo**, a parameterised skill library on a real Go2 ([references.md](references.md)). It found medium granularity (fixed execution functions with LLM-tunable parameters) to be the sweet spot. Low-level primitives are flexible but slow, context-hungry and accumulate errors; high-level macros are efficient but opaque and cannot adapt mid-execution.

The current skill set (six skills) is the atomic tier. Other tiers are loaded as separate skill folders (`skills.dir`, [configuration.md](configuration.md)); building them is on the [roadmap](roadmap.md#future-ideas).

The **planning horizon** (maximum steps per plan) is one config value. Horizon 1, k and "large" give one-step, batch and full-plan behaviour on the same code path.

### Study design

- **Two phases.** Phase one characterises the system objectively, in simulation and from run logs, before any human participants are involved. Phase two is the participant study.
- **Granularity and horizon are independent variables.** Varying both at once makes effects impossible to attribute. The experiment design must decide how they are crossed (open, [roadmap](roadmap.md#open-questions)).
- Experiments run only after the v2 plan is implemented, including escalation on a `failed` verdict ([roadmap](roadmap.md#v2-plan)). Everything that gates them, including the still-undesigned participant protocol, task set and trust measure, is listed in [roadmap.md](roadmap.md#before-experiments).
- **Latency target: 4 s or less per LLM call**, set by the advisor. It is read as the median `total_ms` across all call types, with p90 reported beside it, because a median alone would hide a long worst case. `go2 report` computes it ([run-log.md](../dispatcher/docs/run-log.md#computing-the-study-metrics)).

### OpenClaw as a system-level baseline

OpenClaw (the runtime the predecessor used) is included as a **system-level** baseline. Why this project does not run on OpenClaw is explained in [architecture.md](architecture.md#why-a-purpose-built-dispatcher).

- The baseline is **OpenClaw 2**, set up and run by the student with this project's skills. The predecessor's original OpenClaw install is not used: OpenClaw has moved to version 2, and a baseline on the old version would not use the same skills. Setting it up comes after this system runs smoothly on the robot.
- Assumption: every experimental task can run on both systems.
- Open: whether OpenClaw runs under one granularity condition or all of them. Decide when designing the task set ([roadmap](roadmap.md#open-questions)).
- **What is compared.** Only "first call" and "later calls" exist on both systems: OpenClaw has no plans, so the finer call types apply to this system only. One call here can plan several steps, while an agent runtime may call the model per step, so per-call latency alone misleads. The headline numbers are therefore per task: time to first motion and total model wait. Whether OpenClaw 2's logs give per-call latency and tokens is not yet verified; if they do not, a logging proxy in front of the model API captures both.
- **Progress messages match.** The OpenClaw side shows Telegram progress at the same level of detail as this system ([running.md](running.md#progress-message)): plan, current step, outcome. Progress changes how long a wait feels, so a difference would skew the trust and interaction measures. If OpenClaw 2 cannot match it, the difference is reported as part of the comparison.
- **Caveat for any write-up:** requiring an explicit plan changes model behaviour, and the two systems also differ in context design, prompt, compaction and loop. Differences are therefore attributed to the **system as a whole**, never to planning or to any single component.

### What the predecessor's logs show

Analysis of the predecessor's OpenClaw session logs: 23 sessions and 105 runs, all with a preceding OpenClaw version and its own four skills. Per-turn timing exists only for the 12 July-August sessions on `claude-sonnet-4-6`. There is no robot-state log, so "success" there means the run ended, not that the task worked. These numbers set expectations; they are not baseline results.

| Measure (seconds) | n | Median | p90 | Max |
|---|---|---|---|---|
| LLM turn | 306 | 3.1 | 5.9 | 23.0 |
| Task with 1 skill | 22 | 10.5 | 16.2 | 20.4 |
| Task with 2-3 skills | 16 | 20.5 | 41.8 | 43.9 |
| Task with 4+ skills | 10 | 71.7 | 115.7 | 125.8 |
| First motion, from the Telegram message to the call being issued | 42 | 11.4 | 21.9 | 276 |

- **LLM target.** 75% of LLM turns (230 of 306) and 48% of first-in-run turns (26 of 54) were under the 4 s per-call target.
- **First motion.** From the Telegram message, the median is 5.0 s when turn 1 moves (n=11) and 11.6 s when turn 2 moves (n=27), usually after reading `SKILL.md`. From run start, the same medians are 3.4 s and 9.2 s, and the overall median is 8.0 s. The first run of a fresh session waits a median 10.7 s before the run starts, against 1.2 s later. Telegram time has 1 s resolution.
- **Time split.** About 60% LLM and 40% tools (48 tasks). Median 3 turns per task, p90 9, maximum 21.
- **Context.** 27-58k input tokens per call, about 85% of it fixed (inferred from the fresh-session floor), with 36 tools. This system uses 1.2-2.0k per call, measured on other models. Total input per task is a closer comparison than per call, since a task here also makes several calls: median 3.5-7.2k and maximum 25.7k here.
- **Latency.** Turn latency follows output tokens (Spearman 0.63), not input tokens (0.11, over a narrow range). Input tokens grew with the session (0.85) while first-turn latency did not (-0.02). The smaller context here is therefore not expected to reduce latency by itself.
- **Compaction and retries.** See [architecture.md](architecture.md#why-a-purpose-built-dispatcher). No overflow errors occurred. SDK-level retries are not logged, so they cannot be counted.
- **Errors.** 13 of 101 non-heartbeat runs ended in an error or abort, mostly provider faults. Recovery was the operator resubmitting.
- **Horizon.** One step at a time, and emergent: no instruction sets it. Of 474 turns, 364 made one call, 100 none and 10 several, none with parallel skills. Of 185 moves, 86 were followed directly by a detect. In August, 46 of 245 skill executions chained skills with `&&`, up to 8, with nothing validating the chain. These counts depend on the predecessor's skills and setup, so they do not predict the baseline's horizon.
- **Behaviour.** Unverified success claims, a search that oscillated for 33 turns until aborted, a short command that re-ran an earlier failed task, and the agent editing skill scripts. There is no stop tool and approaches had no obstacle check.

### Preparing the OpenClaw 2 comparison

What the logs imply for the baseline. Details of the harness are decided when it is set up; the task set is settled with the advisor ([roadmap](roadmap.md#open-questions)).

- **Tune the baseline.** Reduced tools rather than the full default profile, so the comparison is not against a strawman; the full tool profile would otherwise count against OpenClaw for avoidable reasons. The skill docs load OpenClaw's default way (names and descriptions in the prompt, the full `SKILL.md` read when needed), because the study compares how each system uses a catalog as an agent runtime normally loads it (user decision). Rejected: inlining the skill docs in the workspace prompt, which would hand OpenClaw a catalog prepared for it. Report what was tuned.
- **Pin and log the settings** that move the numbers: tool profile, thinking level, session reset, heartbeat, cache retention and exec `yieldMs` (at 10,000 ms, skills longer than that return control while still running). The predecessor set almost none of these.
- **Session policy.** A fresh session per task adds startup delay; a shared session grows the context and allows earlier tasks to affect later ones. Choose one, state it, and measure its effect on first motion.
- **Multi-skill tasks.** Task time grows fastest here, and the logs have only 10 such tasks, so the task set needs more. Candidates: find three distinct objects and then take a posture; search for a hidden object within a radius; find a person, approach, wait and return; a 360° scan. Wait steps need a skill on both sides.
- **One clock on both systems.** The logs lack tool start events, physical motion, robot state, task outcome and retries. Skills write these themselves, so both systems are measured the same way, and a logging proxy covers retries.
- **Horizon as a measure.** Log the steps committed per model call and the chain length on OpenClaw 2 with this project's skills, because nothing in OpenClaw sets a horizon and the old logs' counts do not carry over. This remains descriptive ([not a research question](#not-a-research-question)).
- **Error and resubmission rules, set before running.** Decide how provider errors count and whether a resubmitted task is one task or two, since merging runs inflates task time.
- **Progress.** The predecessor's OpenClaw had no plan or step structure and a median of one logged outbound message per task, so matching this system takes explicit work.
- **Wrong-context actions.** Count actions caused by earlier session content.
- **Cache.** 22 of 39 first turns with the same prompt hash and a gap under 5 minutes still went cold, unexplained, with a penalty of about 1.3 s. Record cache hits per call on both systems.
- **Re-measure compaction.** These figures come from an older version, so OpenClaw 2 may behave differently.

### Running the skills on OpenClaw (proposal)

**Status: proposal, not approved. Nothing here is built.** Its open point is tracked in the [roadmap](roadmap.md#open-questions). On approval each part moves into its owning doc (listed at the end) and this subsection shrinks to a pointer.

OpenClaw 2 gets a standalone skill catalog generated from this project's `skills/` folder, and nothing else of this system: no dispatcher, wrapper, robot service, vision service, lease, verification or `contract` code. The study asks how well each system uses a given skill catalog, so OpenClaw gets the catalog the way an agent runtime normally would, not this system's design.

- **A script generates the OpenClaw catalog; `skills/` stays the source.** One folder per skill, each with a clean `SKILL.md` and the skill's own module, plus a direct runtime. Injection happens at generation time: the catalog carries direct modules, with the same interface, in place of `skills/runtime/`, so neither the catalog nor this system selects an implementation at run time. Values the direct runtime needs (network interface, detector weights path, each skill's move limit) are written into the catalog from this repository's config and `SKILL.md` files when it is generated. The output is a build folder ignored by git: it is derived from tracked sources, CI checks the generator, and a committed copy could drift from them.
- **Clean `SKILL.md`.** The frontmatter keeps only `name` and `description`, the fields OpenClaw reads. Everything this system uses (`entrypoint`, `params`, `expect`, `requires`, `moves`, `uses_vision`) is dropped. The parameters go into the body as a plain section (names, types, allowed values, ranges), with no defaults because the script applies none, and one "How to run" line, as the predecessor's `SKILL.md` had. The rest of the body is copied unchanged, except the Effect and Limits sections of `walk` and `turn`: they describe the closed-loop stop, so the generator takes them from an open-loop text kept beside it, and OpenClaw reads what its runtime does.
- **Clean skill code, needs approval (architecture).** The copied code reads no environment variable and imports nothing of `contract` or `services`. Today each skill module imports both (`contract.policy`, `contract.runtime`, `contract.schema`, `contract.constants`, `contract.vision`, `services.robot.ramp`, and `services.vision.client` and `services.vision.protocol` in `detect_object`). Proposed split: each skill module keeps only what describes the skill (its speeds, direction mapping and body) and imports only `skills.runtime` and the standard library; the result type, error codes and detector class list come from the runtime's interface; a constant shared with the dispatcher, such as turn's `YAW_SIGN`, stays in `contract` and the generator writes its value into the catalog. The body asks the runtime for a move with its velocity, nominal time and target only. This system's settings (`POLICY`, the motion cap and lead time) move to a module of their own in the skill's folder, which imports the skill module for its speeds and nominal time (never the reverse), and hands the cap and lead time to this system's runtime through `run_skill`. The registry (`dispatcher/registry.py`) reads `POLICY` from that module instead of the entrypoint, and the skill package's `__init__` and `__main__` take it from there. The generator does not copy that module and writes the catalog's own `__init__` and `__main__`. The `uses_vision` registry check ([contract.md](../contract/docs/contract.md#skillmd-frontmatter)) then looks at the runtime call instead of a `services.vision.client` global.
- **What the direct runtime does per skill.**
  - `walk`, `turn`: timed open-loop motion at the skill's own speeds, then `StopMove`, as the predecessor's `walk.py` did. The response has `closed_loop: false` and `walked_m` / `turned_deg` `null`, as the catalog's open-loop Limits text says. This system's closed-loop stop on measured position and yaw ([robot.md](../services/robot/docs/robot.md#motion)) is its motion design, not part of the catalog.
  - `sit`, `stand`, `stretch`: the same SDK actions and settle waits.
  - `detect_object`: loads the detector and reads one camera frame in its own process on every call, as the predecessor's script did. `angle_deg` and `distance_m` come from a copy of the same box functions (`services/vision/boxes.py`), so the response keeps its schema. Whether the load fits OpenClaw's exec `yieldMs` is measured after implementation.
  - `state_before` and `state_after`: read in the process.
- **No param checks in the catalog** (the move limit below is the one deliberate check, and it is there for safety). Catalog scripts usually parse their arguments and nothing more; the predecessor's checked no range and turned an unknown direction into `forward`. The dispatcher's validation and defaults stay a feature of this system. A missing or wrong param reports `exception`, never a silent default.
- **Two safety guards in the direct runtime.** They protect people near the robot, so they are not an advantage of either system, and they never correct a value for the model:
  - Obstacle avoidance confirmed on before any move, as the robot service does. The predecessor moved with the plain sport client.
  - A hard limit on one move, the `SKILL.md` maximum: a `walk` or `turn` beyond it fails with an error and does not move.
  - The [supervised-operation rules](safety.md#supervised-operation-rules) apply unchanged. OpenClaw has no stop word wired to this system's [stop path](safety.md#the-stop-path), so the e-stop in hand is the only stop.
- **Where it lives.** The generator, the direct runtime and the open-loop texts live in `skills/openclaw/`, owned by a new OpenClaw agent. The registry skips the folder, because it has no `SKILL.md`. It sits inside the `skills` root package, so three import-linter contracts get an exception for `skills.openclaw` and nothing else: the skills contract (the SDK, `cyclonedds` and the detector stack: `torch`, `ultralytics`, `cv2`), "Only the vision service imports the detector stack", and the SKILL.md parser contract, because the generator parses `SKILL.md`. The generator copies `services/vision/boxes.py` as a file rather than importing it, and reads the config file with `tomllib` rather than through `dispatcher.config`. A new contract keeps every other module from importing `skills.openclaw` ([testing.md](../tests/docs/testing.md#import-boundaries)).
- **Tests in the default suite, so CI runs them:** generate into a temporary folder, then check that each frontmatter holds only `name` and `description`, that no generated module reads the environment, that the catalog imports only the standard library, the SDK, the detector stack and its own modules (nothing of `contract` or `services`), and that each skill runs once against a fake SDK.
- **This system's catalog is not generated.** `skills/` is already its catalog, and its `SKILL.md` files feed the registry hash and golden files; a generation step would add a layer with no reader.
- **OpenClaw's own folder holds all its configuration**, only on the computer that runs OpenClaw, not in this repository: the catalog path (`skills.load.extraDirs` pointing at the generated folder), a few workspace lines if the "How to run" lines are not enough, and the usual speed-ups: minimal tools with exec limited to skill commands, low thinking, heartbeat off, a fresh session per task, caching on, each pinned and logged as listed above. The catalog loads OpenClaw's default way ([Tune the baseline](#preparing-the-openclaw-2-comparison)).
- **OpenClaw gets only each skill's JSON line**, never this system's verification verdict. Verification is one of the compared components.
- **Costs that stay on OpenClaw's side and are reported:** DDS init and a state subscription on every call, the detector load on every `detect_object`, the read of each `SKILL.md`, no verification and no param validation.

Owning docs on approval: [skills.md](../skills/docs/skills.md) (the skill module split), [contract.md](../contract/docs/contract.md) (the clean `SKILL.md` format, where `POLICY` lives, the `uses_vision` check), the registry change in `dispatcher/registry.py` (`dispatcher-dev`), a doc in `skills/openclaw/` (generator, direct runtime, tests), [testing.md](../tests/docs/testing.md#import-boundaries) (the contract exception), [vision.md](../services/vision/docs/vision.md) (detection in the skill process), [safety.md](safety.md) (guards in the direct runtime). The new agent and its row in `.claude/ownership.json` go to `claude-config-dev`.

### Not a research question

"Does explicit planning help?" is explicitly **not** a research question. No internal step-by-step baseline is planned, and the OpenClaw comparison cannot answer it either (see the caveat above).

## People and roles

| Person | Role |
|---|---|
| Shalom Prinz | Student; designs and builds the system. |
| The advisor (professor) | Drives the research direction and reviews design documents. Prefers to plan together and asks pointed technical questions; design changes that affect the study go through him. |
| Achiya | Works with the lab's Go2 at the low level. The person to ask about robot-side facts: SDK topics, odometry, state fields. |
| Tamir Ashwal | Previous student; author of the predecessor system and its skill scripts. |

## Current status

- **v1 is implemented** and tested against the stub backend: the dispatcher loop, six skills, the stop path and limits, CLI and Telegram transports, and the run log.
- **The real backend has run on the robot** in supervised runs with OpenRouter free models (logs in `logs/openrouter/real/`) and with Claude Sonnet 5.5 (`logs/anthropic/real/`). Robot-side values not yet measured by a run stay open in the supervised checklist in [robot.md](../services/robot/docs/robot.md).
- **Both LLM requests have run on the live API**: Claude Sonnet 5.5 with `thinking: between_tools` and auto tool choice, and OpenRouter. The Claude prompt-caching request is not yet verified live. See [llm.md](../dispatcher/docs/llm.md#live-api-verification-status).
- All numeric limits are starting values to be tuned from logs and robot runs.
- Next: latency, measured with Claude; then the rest of the v2 plan (escalation) and experiment design. See [roadmap.md](roadmap.md).
