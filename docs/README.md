# Documentation

These docs are the single source of project knowledge for the Go2 LLM dispatcher: what the project is, why it is built this way, how it behaves, and what comes next. Together with the code it should be enough to pick up the project without any other source.

New to the project? Read [project](project.md), then [architecture](architecture.md), then [loop and context](../dispatcher/docs/loop-and-context.md). To get something running, go to [setup](setup.md) and [running](running.md).

## Documents

Each document owns one topic. Other documents link to the owner instead of repeating it.

Docs live in thirteen folders: shared documents that cover the whole system in `docs/` (this folder), contract documents in `contract/docs/`, dispatcher documents in `dispatcher/docs/`, the shared backend document in `services/backend/docs/`, the shared SDK document in `services/sdk/docs/`, robot documents in `services/robot/docs/`, vision documents in `services/vision/docs/`, skill documents in `skills/docs/` and `skills/openclaw/docs/`, the test-infrastructure document in `tests/docs/`, the demo video document in `tools/demo_video/`, the Claude Code hooks document in `.claude/hooks/`, and the Claude Code scripts document in `.claude/scripts/`.

### Shared (`docs/`)

Documents that cover the whole system or more than one package.

| Document | Owns |
|---|---|
| [project.md](project.md) | What the project is and why it exists: research direction and study design, the advisor's requirements, OpenClaw as a system-level baseline and its caveat, what the predecessor's OpenClaw logs show, preparing the OpenClaw 2 comparison, what is explicitly not a research question, people and roles, current status. |
| [architecture.md](architecture.md) | Components and data flow, process model, repository layout, glossary, why a purpose-built dispatcher instead of OpenClaw (with what was lost and how it is covered), cross-cutting design decisions. |
| [safety.md](safety.md) | Everything that limits or stops the robot: the stop path and stop word, step timeouts, task time limit, motion budget, single-instance lock, orphan handling, the e-stop, supervised-operation rules. |
| [configuration.md](configuration.md) | Every config key (type, default, tunable or not), `.env` and secrets, precedence, CLI overrides, path resolution, validation rules. |
| [setup.md](setup.md) | Installing on a development machine and on the lab machine (uv, robot and vision extras, CycloneDDS troubleshooting, network interface, YOLO weights), Python version, verifying an install. |
| [running.md](running.md) | Operating the system: CLI commands and exit codes, Ctrl+C, Telegram setup, commands and replies, stub vs real backend, switching skill sets. |
| [roadmap.md](roadmap.md) | What comes next: the v2 plan (pending verification work, escalation, existing seams), future ideas, open questions (including experiment design), the gate before experiments, and pending human work with owners. |
| [references.md](references.md) | External documentation and papers, each with one line on why it matters to the project. |

### Contract (`contract/docs/`)

The `contract` package: what the dispatcher, the skills and the services agree on.

| Document | Owns |
|---|---|
| [contract.md](../contract/docs/contract.md) | The skill contract: skill files (`SKILL.md` frontmatter and body, `skill.toml`, expectations and preconditions), invocation and the process environment, the common response schema, error codes, policies (timeout and motion cost), the shared wire framing, backend selection, the process helpers and shared constants. |

### Dispatcher (`dispatcher/docs/`)

The `dispatcher` package: the loop, the LLM layer and the run log.

| Document | Owns |
|---|---|
| [loop-and-context.md](../dispatcher/docs/loop-and-context.md) | The dispatcher loop: the `submit_plan` plan contract, plan validation and the whole-plan pre-check, return reasons, what counts as a failure and as an LLM call, budgets, preconditions, step verdicts (fault detection and goal verification), task outcome codes and their operator messages, the fixed-slot context layout and every fixed text the model sees. |
| [llm.md](../dispatcher/docs/llm.md) | The LLM layer: provider and model choice, Sonnet 5.5 parameter constraints and the request we send (auto tool choice, non-strict tools, minimal thinking via `between_tools`, no temperature, `max_tokens`), schema retry, horizon rejection (not truncation) and its monitoring rule, infrastructure retries, live-API verification status. |
| [execution.md](../dispatcher/docs/execution.md) | How the dispatcher runs a step: the execution parts (child environment, skill process, kill switch, control connection, stop path, step outcome, executor), the order of a step, and the execution result types. |
| [run-log.md](../dispatcher/docs/run-log.md) | The run log as the study dataset: files, envelope, every record type, `index.jsonl`, how records are produced (typed events, the writer, observers) and how to add a record type, and how to compute each study metric from the log. |

### Shared backend (`services/backend/docs/`)

The `services.backend` package: what both services share about the backend they run on.

| Document | Owns |
|---|---|
| [backend.md](../services/backend/docs/backend.md) | The shared backend package: the stub state file (the simulated world both services read) and the one DDS init per process. |

### Shared SDK package (`services/sdk/docs/`)

The `services.sdk` package: the SDK and detector calls this system and the OpenClaw catalog both make, and their shared rule for when a walk or turn is over.

| Document | Owns |
|---|---|
| [sdk.md](../services/sdk/docs/sdk.md) | The package's modules, how a caller asks when a move is over, what each system adds around them, and why one package serves both. |

### Robot (`services/robot/docs/`)

The `services.robot` package: the robot service, its protocol and client, the real and sim backends, and the utilities.

| Document | Owns |
|---|---|
| [service.md](../services/robot/docs/service.md) | The robot package: its client surface, the robot service and its lease, the stub backend (sim robot) and fault injection. |
| [robot.md](../services/robot/docs/robot.md) | The Go2 EDU side: robot facts, SDK and DDS usage, state sampling and the posture rule, the real backend, settle waits, robot-side open questions (odometry, real `stand` calls, `Move` while sitting), and the supervised robot checklist with its recorded results. |

### Vision (`services/vision/docs/`)

The `services.vision` package: the vision service, its protocol and client, and the detectors.

| Document | Owns |
|---|---|
| [vision.md](../services/vision/docs/vision.md) | The vision package: its client surface, the vision service, the stub camera, and object detection on the robot (camera, YOLO weights, box classification). |

### Skills (`skills/docs/`)

The `skills` package: the skill runtime and the skills.

| Document | Owns |
|---|---|
| [skills.md](../skills/docs/skills.md) | The skills package: the skill runtime (`skills/runtime/`), one folder per skill, catalog generation and registry hash, the skills, how to add a skill and run one by hand. |
| [openclaw.md](../skills/openclaw/docs/openclaw.md) | The OpenClaw catalog generator (`skills/openclaw/`): the generated catalog, its direct runtime's interface and the written-in values. |

### Analysis (`analysis/docs/`)

The run-log report, owned by the `runs-analyzer` agent.

| Document | Owns |
|---|---|
| [report.md](../analysis/docs/report.md) | The `go2 report` latency report: what it computes and prints, its arguments, and the default motion and stationary skill lists. How each study metric is computed from the log stays in [run-log.md](../dispatcher/docs/run-log.md). |

### Tests (`tests/docs/`)

The test infrastructure, owned by the `tests-dev` agent.

| Document | Owns |
|---|---|
| [testing.md](../tests/docs/testing.md) | Running the tests: layout, markers and opt-in flags (live LLM, robot), helpers and fakes, golden files. |

### Tools (`tools/`)

Scripts outside the system, each owned by its own agent.

| Document | Owns |
|---|---|
| [demo_video/README.md](../tools/demo_video/README.md) | Making the demo videos (robot footage beside a mock of the Telegram chat), owned by the `video-editor` agent: pipeline, making a new video, pitfalls, review, the current edit, asset licences. |

### Claude Code (`.claude/`)

The Claude Code setup (agents, skills, hooks, scripts, settings), owned by the `claude-config-dev` agent.

| Document | Owns |
|---|---|
| [hooks/README.md](../.claude/hooks/README.md) | The Claude Code hooks: what each does, when it blocks, and why they are built that way. |
| [scripts/README.md](../.claude/scripts/README.md) | The Claude Code scripts agents run on demand, such as the reviewer's change preview: usage and what each output section means. |

The repository root also has a short [README](../README.md) (one paragraph, quick start, link here) and `CLAUDE.md` (working instructions for Claude Code sessions on this repo).

## Maintaining these docs

- **The docs are the source of truth** for why the project is built as it is and for the contracts others depend on (plan schema, skill response schema, config keys, outcome codes, log record types, fixed texts). The code is the source of truth for everything else it states unambiguously; do not restate it.
- **A change that affects behaviour updates the owning document in the same commit.** If the docs and the code disagree, fix one of them; do not leave the difference standing.
- **Decisions are recorded with their reasons in the owning document**, in a short "Design decisions" section: the decision, why, and any alternative that was seriously considered and rejected. There is no separate decisions log.
- **Open questions and pending work live in [roadmap.md](roadmap.md)**, each with an owner or the way it gets resolved. When one is resolved, move the result into the owning document (as a fact or a design decision) and remove it from the roadmap.
- **Describe current behaviour.** Mark starting values that are expected to be tuned as *tunable*. Mark facts not yet checked on the robot or against the live API as *unverified*. Robot checklist results go in [robot.md](../services/robot/docs/robot.md).
- **One purpose per document.** Link to the owner instead of copying; add a new document only for a topic no existing one owns, put it in the folder of the package it covers (or here if it covers more than one), and list it in the matching table above.
- **Keep only knowledge worth maintaining.** No process history (task numbers, commit lists, review rounds), no drafting artefacts.
- **No personal contact details** (emails, phone numbers). Names and roles only.
- Plain, concise, technical Markdown.
- **Folder `CLAUDE.md` files** (`contract/`, `dispatcher/`, `services/`, `services/backend/`, `services/robot/`, `services/sdk/`, `services/vision/`, `skills/`, `tests/`) are the agent entry point for that folder: commands, a Doc | Covers table and gotchas, linking here for everything else. They do not own topics; a rule that explains behaviour belongs in the owning document.
