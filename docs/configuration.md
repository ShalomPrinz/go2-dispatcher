# Configuration

Configuration is defined in `dispatcher/config.py` (pydantic models); `config.example.toml` lists every key with its default. This page describes every key it accepts, where values come from, and how they are validated.

## Sources and precedence

1. Defaults in `config.py`.
2. A TOML file, `config.toml` by default or the path given with `--config PATH`.
   - If you do not pass `--config` and `./config.toml` is missing, the defaults are used and this warning is printed to stderr: `Warning: config.toml not found; using default configuration.`
   - If you pass `--config` and the file is missing, that is a config error.
3. CLI flags that override specific keys (see [CLI overrides](#cli-overrides)).

Start from the committed example: `cp config.example.toml config.toml`.

Secrets are never config keys. They come only from environment variables (see [`.env`](#env-file)).

## Base dir and paths

- **Base dir** is the folder that holds the loaded config file. If no config file was loaded, it is the current working directory.
- The four path keys (`skills.dir`, `log.dir`, `stub.state_file`, `robot.yolo_weights`) are resolved against the base dir when the config is loaded. A leading `~` is expanded. Absolute paths are kept as they are. The loaded `Config` holds absolute paths.
- `.env` is read from the base dir.
- Every skill and utility subprocess runs with the base dir as its working directory.
- `log.dir` is created if it is missing. If it cannot be created, that is a config error.

So `go2 --config /lab/exp1/config.toml run ...` writes logs under `/lab/exp1/logs/` (in `anthropic/stub/` with the defaults) and reads `/lab/exp1/.env`, whatever the current directory is.

## Keys

Every section and every model rejects unknown keys (`extra="forbid"`). *tunable* marks a starting value that is expected to be tuned from logs and robot runs (marked `(tunable)` in code comments and the example file).

Types:
- **int** keys reject floats, strings and booleans (`3`, not `3.0`).
- **float** keys also accept TOML integers (`300` is fine; stored as a float). They reject booleans, strings (also numeric ones such as `"1.5"`), `nan` and `inf`/`-inf`.
- **str** keys must be strings.

### `[run]`

| Key | Type | Default | Meaning |
|---|---|---|---|
| `condition` | str | `""` | Free-text experiment label. Copied into `task_start` and `index.jsonl`. |

### `[llm]`

| Key | Type | Default | Rule | Meaning |
|---|---|---|---|---|
| `provider` | `"anthropic"` \| `"openrouter"` | `"anthropic"` | | Planner API ([llm.md](../dispatcher/docs/llm.md#provider-and-model)). Selects the API key (`ANTHROPIC_API_KEY` / `OPENROUTER_API_KEY`) and the log folder `{log.dir}/{provider}/{backend}/`. Logged in `task_start.config` and `index.jsonl`. |
| `model` | str | `"claude-sonnet-5-5"` *tunable* | required when `provider = "openrouter"` | Anthropic model id, or with `openrouter` an OpenRouter model id (for example a `:free` model). Logged in `task_start.config` and `index.jsonl`. |
| `max_tokens` | int | `8192` | ≥ 1 | `max_tokens` for each request. |
| `thinking` | `"between_tools"` \| `"adaptive"` | `"between_tools"` | | Sent as `thinking={"type": ...}`. `between_tools` is the lowest setting (no extended thinking; [llm.md](../dispatcher/docs/llm.md#sonnet-55-parameter-constraints)); `adaptive` lets the model think (use it only as a deliberate experimental condition). Logged in `index.jsonl`. Anthropic only: ignored with `provider = "openrouter"` (not sent; `null` in `index.jsonl`). |
| `request_timeout_s` | float | `60.0` *tunable* | > 0 | Upper limit for one HTTP attempt. Each attempt uses `min(request_timeout_s, remaining task time)`. |
| `infra_backoff_s` | list of float | `[1.0, 4.0]` | each ≥ 0 | Retries after transport or overload errors: one retry per value, sleeping that many seconds before it (`[]` = no retries). Infra retries are not LLM calls. A `retry-after` header can raise a sleep, capped at 30 s. |

There is no `temperature` key (adding one is an unknown-key error), and `tool_choice` is not configurable. The request these keys feed, and why it is shaped that way for Sonnet 5.5, is in [llm.md](../dispatcher/docs/llm.md#the-request). Read it before changing `llm.model`.

### `[loop]`

| Key | Type | Default | Rule | Meaning |
|---|---|---|---|---|
| `planning_horizon` | int | `5` *tunable* | ≥ 1 | Maximum steps in one plan. A plan with more steps is rejected, not truncated. Also the tool schema's `maxItems`. |
| `max_failures` | int | `3` *tunable* | ≥ 1 | The task ends `FAILURE_BUDGET_EXHAUSTED` when the failure count reaches this. |
| `max_llm_calls` | int | `20` *tunable* | ≥ 1 | LLM calls per task, schema retries included. When it is reached, the task ends `CALL_BUDGET_EXHAUSTED`. Its interaction with the horizon: [loop-and-context.md](../dispatcher/docs/loop-and-context.md#horizon-and-call-budget). |
| `task_time_limit_s` | float | `300.0` *tunable* | > 0 | Wall-clock limit per task. When it is reached, the task ends `TIME_LIMIT_EXCEEDED`. |
| `context_history_k` | int | `10` *tunable* | ≥ 1 | How many of the latest executed entries are shown in the context. Older entries are counted, not shown. |

### `[motion_budget]`

| Key | Type | Default | Rule | Meaning |
|---|---|---|---|---|
| `max_distance_m` | float | `10.0` *tunable* | ≥ 0 | Commanded travel allowed per task, in metres. |
| `max_rotation_deg` | float | `720.0` *tunable* | ≥ 0 | Commanded rotation allowed per task, in degrees. |

### `[skills]`

| Key | Type | Default | Meaning |
|---|---|---|---|
| `dir` | path | `"skills"` | Skill set folder loaded by the registry: a folder of skill folders. Each subfolder with a `SKILL.md` is one skill (it needs a `skill.toml` too); others (such as `skills/runtime/`) are skipped. |

### `[robot]`

| Key | Type | Default | Rule | Meaning |
|---|---|---|---|---|
| `backend` | `"stub"` \| `"real"` | `"stub"` | | Which backend the skill processes use. |
| `network_interface` | str | `""` | required (non-blank) when `backend = "real"` | NIC connected to the robot, for example `"enp0s31f6"`. Passed to skills as `GO2_IFACE`. |
| `yolo_weights` | path | `"models/yolo26s.pt"` | | YOLO weights for `detect_object` on the real backend. Never downloaded automatically. Why this model: [vision.md](../services/vision/docs/vision.md#design-decisions). |

### `[stub]`

| Key | Type | Default | Rule | Meaning |
|---|---|---|---|---|
| `time_scale` | float | `0.1` | > 0 | Multiplies every simulated duration (motion loops, settle waits, detection delay). |
| `initial_posture` | `"standing"` \| `"sitting"` | `"standing"` | | Posture written to the state file, with the pose reset to the origin, at startup by `run`, `go2 bot` and `--reset-stub`. |
| `state_file` | path | `"logs/.stub_state.json"` | | JSON file that holds the stub posture and odometry pose. Shared by all skill processes. |
| `room` | str | `""` (no room) | empty, or the name of a file in `dispatcher/stub_rooms/`; exclusive with a non-empty `objects`; must be empty when `backend = "real"` | A tracked, named stub world ([below](#stub-rooms)). Its `objects` become `stub.objects`. |
| `objects` | table str → `{x, y, height_m?}` | `{}` | keys are COCO class names; `x`, `y` finite numbers; optional `height_m` > 0, required for classes without a default height; no other keys | Objects in the stub world, in metres in the world (odometry) frame: the robot starts at (0, 0) facing +x, +y is left. The stub camera projects them from the current pose. Passed to skill processes as `GO2_STUB_OBJECTS`; see [service.md](../services/robot/docs/service.md#stub-backend) for the default heights and [vision.md](../services/vision/docs/vision.md#stub-camera) for the projection. |
| `faults` | list of `{step, kind}` | `[]` | `step` int ≥ 1, unique; `kind` one of the [fault kinds](../services/robot/docs/service.md#fault-injection) (`contract.faults.FaultKind`, [contract.md](../contract/docs/contract.md#the-package)); must be empty when `backend = "real"` | Faults injected by dispatched step number (counted across the task). See [service.md](../services/robot/docs/service.md#fault-injection). |

COCO class names that contain a space must be quoted as TOML keys:

```toml
[stub]
objects = { chair = { x = 2.0, y = -1.0 }, "cell phone" = { x = 1.5, y = 0.5, height_m = 0.15 } }
faults = [ { step = 2, kind = "hang" } ]
```

The 80 class names are in `contract/vision.py` (`COCO_CLASSES`).

#### Stub rooms

A room is a stub world kept in the repo: one file `dispatcher/stub_rooms/<name>.toml` with a one-line `description` and an `objects` table in the `stub.objects` format. Adding a file adds a room; no code changes. Rooms are found relative to the package, not the base dir, so every config folder can use them. With `stub.room` set, the room's objects replace `stub.objects` after validation, so `task_start.config` logs both the room name and the objects the stub saw ([run-log.md](../dispatcher/docs/run-log.md#task_start)).

| Room | Objects | Use |
|---|---|---|
| `bottle_ahead` | bottle at (3.0, 0.0) | approach a target straight ahead |
| `cluttered` | chair (1.0, 0.0), person (0.0, 2.5), cup (−2.0, 0.0, 0.12 m high) | the chair 0.85 m ahead limits walks; the person to the left for search and approach |
| `empty` | none | nothing to find; every obstacle distance is null |
| `dog_behind` | dog at (−2.5, 0.3), 0.5 m high | the target is visible only after turning around |

```toml
[stub]
room = "cluttered"
```

### `[log]`

| Key | Type | Default | Meaning |
|---|---|---|---|
| `dir` | path | `"logs"` | Root of the run logs. Each task goes to `{dir}/{llm.provider}/{robot.backend}/` with that folder's own `index.jsonl`; the folder is derived, not configurable ([run-log.md](../dispatcher/docs/run-log.md#files)). The single-instance lock file `.dispatcher.lock` is at the root, and so are the [robot service](../services/robot/docs/service.md#robot-service)'s socket `robot.sock` and its lock file `robot.lock`; a Unix socket path is limited to about 107 bytes. |

### `[telegram]`

| Key | Type | Default | Meaning |
|---|---|---|---|
| `allowed_user_ids` | list of int | `[]` | Numeric Telegram user ids the bot answers. Empty means the bot answers nobody (it prints a warning at startup). |

## Validation rules

Each failure below is a config error:

- An unknown key in any section (reported as `<section>.<key>: unknown key`).
- A value of the wrong type (see the type notes above).
- `robot.backend = "real"` with a blank `robot.network_interface`.
- `robot.backend = "real"` with a non-empty `stub.faults`.
- `stub.faults[].kind` not one of the [fault kinds](../services/robot/docs/service.md#fault-injection) (`contract.faults.FaultKind`, [contract.md](../contract/docs/contract.md#the-package)); `stub.faults[].step` not an integer ≥ 1; the same step listed twice.
- `stub.room` that names no file in `dispatcher/stub_rooms/` (the message lists the available rooms); `stub.room` together with a non-empty `stub.objects`; `robot.backend = "real"` with a non-empty `stub.room`; a room file that is invalid TOML, lacks `description` or `objects`, has another key, or has objects that break the `stub.objects` rules below.
- `stub.objects` key not in `COCO_CLASSES`, or an entry that breaks the rules of `contract.stub.parse_objects` (missing `x` or `y`, a non-finite number, `height_m` ≤ 0, an extra key, or no `height_m` for a class without a default). The config check calls `parse_objects`, so it cannot drift from what the skill process accepts. The removed key `stub.detections` is reported as `stub.detections: unknown key`.
- Integers ≥ 1: `planning_horizon`, `max_failures`, `max_llm_calls`, `context_history_k`, `max_tokens`.
- Floats > 0: `task_time_limit_s`, `request_timeout_s`, `stub.time_scale`.
- Floats ≥ 0: `max_distance_m`, `max_rotation_deg`, every value in `infra_backoff_s`.
- `llm.thinking` not one of `between_tools`, `adaptive`.
- `llm.provider` not one of `anthropic`, `openrouter`; `llm.provider = "openrouter"` without an explicit `llm.model`.
- Any float key given a boolean, a string, `nan` or `±inf`.
- Invalid TOML, an unreadable file, an explicit `--config` path that does not exist, or a `log.dir` that cannot be created.

## Exit codes

Any config error prints `Config error: <message>` to stderr and exits with code **2**. Several errors in one file are joined with `; `. Example:

```
$ go2 --config bad.toml catalog
Config error: loop.planning_horizon: Input should be greater than or equal to 1; loop.colour: unknown key
```

Other startup errors also exit with code 2 (registry error, missing API key or bot token, lock held). See [running.md](running.md#exit-codes).

## CLI overrides

`go2` overrides these keys. They are applied before validation, so the same rules apply:

| Flag | Key |
|---|---|
| `--backend stub\|real` | `robot.backend` |
| `--horizon N` | `loop.planning_horizon` |
| `--fault STEP:KIND` (repeatable) | replaces `stub.faults` |
| `--room NAME` | `stub.room`, and sets `stub.objects` to `{}` (replaces the config's world); an empty `NAME` is no override |

A malformed `--fault` value is a config error, and so is `--fault` together with the real backend; `--room` follows the `stub.room` rules. `go2 bot` takes only `--config`.

## `.env` file

Secrets come only from environment variables:

| Variable | Needed by |
|---|---|
| `ANTHROPIC_API_KEY` | `run`, `go2 bot` with `llm.provider = "anthropic"` (only when a real LLM client is built) |
| `OPENROUTER_API_KEY` | the same, with `llm.provider = "openrouter"` |
| `TELEGRAM_BOT_TOKEN` | `go2 bot` |

A `.env` file in the base dir is read by a small built-in parser (no `python-dotenv`):

```
# comment
ANTHROPIC_API_KEY=sk-ant-...
OPENROUTER_API_KEY=sk-or-...
export TELEGRAM_BOT_TOKEN="123456:ABC..."
```

- One `KEY=VALUE` per line. A leading `export ` is allowed.
- Blank lines and lines that start with `#` are ignored. Lines without `=` are also ignored.
- Keys and values are trimmed. One pair of matching single or double quotes around the value is removed. There is no interpolation.
- **Real environment variables win** over `.env` values.
- A missing `.env` is not an error.

Secrets are never written to the run log, never printed, and never passed to skill subprocesses: the executor removes `ANTHROPIC_API_KEY`, `OPENROUTER_API_KEY` and `TELEGRAM_BOT_TOKEN` from the child environment. Only the key of the configured provider is required; a missing one prints `Missing <VARIABLE>.` and exits 2.

## Where the other tunables live

Some *tunable* values are named constants in code, not config keys:

| Value | Where |
|---|---|
| Per-skill timeouts and settle waits (`TIMEOUT_S`, `SETTLE_S`) | Module constants used by `POLICY` in `skills/<skill>/settings.py` (`TIMEOUT_S`) and by the body in `skill.py` (`SETTLE_S`) ([contract.md](../contract/docs/contract.md#policies)) |
| Move-loop timeout rule and command period (`MOTION_BASE_S`, `MOTION_FACTOR`, `CMD_PERIOD_S`) | Module constants in `skills/runtime/motion.py` (`CMD_PERIOD_S` in `services/sdk/constants.py`), shared by `walk` and `turn` ([contract.md](../contract/docs/contract.md#policies)) |
| Walking speed, yaw rate | `VELOCITY_MPS` in `skills/walk/skill.py`, `YAW_RATE_RPS` in `skills/turn/skill.py` |
| Start-ramp lead time of the open-loop fallback of walk and turn; the stub's dead time | `LINEAR_RAMP_S`, `YAW_RAMP_S` in `services/sdk/constants.py`, used as `LEAD_S` in `skills/walk/skill.py` and `skills/turn/skill.py` ([robot.md](../services/robot/docs/robot.md#motion)) |
| Walk's and turn's time caps | `CAP_FACTOR`, `CAP_S` in `skills/walk/skill.py` ([skills.md](../skills/docs/skills.md)) and `skills/turn/skill.py` ([robot.md](../services/robot/docs/robot.md#motion)) |
| Yaw- and distance-target stop margins and state age limit | `YAW_STOP_MARGIN_RAD`, `DISTANCE_STOP_MARGIN_M`, `MAX_STATE_AGE_S` in `services/sdk/move.py` ([service.md](../services/robot/docs/service.md#robot-service)) |
| Posture thresholds | `POSTURE_SITTING_MAX_M`, `POSTURE_STANDING_MIN_M` in `services/sdk/state.py` ([robot.md](../services/robot/docs/robot.md#posture-rule)) |
| Detector thresholds and camera grab | `IMGSZ`, `CONF` in `services/sdk/yolo.py`; `CAMERA_TIMEOUT_S`, `GRAB_ATTEMPTS` in `services/sdk/camera.py` ([vision.md](../services/vision/docs/vision.md#object-detection)) |
| `StopMove` settle wait | `SETTLE_S` in `services/robot/stop_move.py` |
| `stop_move` and `read_state` utility timeouts | The `SkillPolicy` of the `STOP_MOVE` and `READ_STATE` descriptors in `services/robot/protocol.py` |
| Stub durations and body heights | Constants at the top of `services/robot/backends/sim.py` |

## Design decisions

- **Secrets only from environment variables or `.env`**, never config keys; real environment variables win; they are removed from skill processes and never logged. The full config can then be logged with every task (`task_start.config`) without leaking anything, and skills never see credentials.
- **Relative paths resolve against the config file's folder (the base dir), which is also every subprocess's working directory.** A config folder is self-contained, so a run behaves the same whatever the current directory is.
- **Unknown keys and loosely typed values are errors** (`extra="forbid"`, strict ints and finite floats), not warnings: a misspelt or mistyped key stops startup with exit code 2 instead of being ignored.
- **The infra retry count is `len(infra_backoff_s)`**, not a separate key: one list cannot disagree with itself. Rejected: a count plus a list, which needed a cross-check and allowed unused values.
- **CLI overrides go through the same validation** as the file: they are applied to the raw data before the models are built.
- **Every starting value is a config key or a named constant**, never inline ([architecture.md](architecture.md#design-decisions)).
- **Stub rooms are tracked TOML files in the package (`dispatcher/stub_rooms/`), selected by `stub.room` or `--room`.** A named world is repeatable across runs and config folders, and the run log records which one was used; adding one is a data change. They are found relative to the package, so no path key is needed. The resolved objects are written into `stub.objects`, so the stub, the skills (`GO2_STUB_OBJECTS`) and the log see one world. Rejected: rooms under the base dir (each config folder would need its own copy); a room merged with `stub.objects` (the logged world would be harder to read and the room name alone would no longer describe it).
- **`stub.room` and a non-empty `stub.objects` are mutually exclusive; `--room` replaces the config's world.** Both set is ambiguous, so it is an error. The flag also clears `stub.objects`, like `--fault` replaces `stub.faults`, so `go2 --room NAME` works with any config, including one that lists objects. An explicit `objects = {}` next to `room` is accepted, so `config.example.toml` can show both keys.
