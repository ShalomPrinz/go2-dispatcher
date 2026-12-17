# OpenClaw catalog

`skills/openclaw/` generates the skill catalog OpenClaw 2 runs in the study: one folder per skill with a clean `SKILL.md` and the skill's own `skill.py`, a `go2-skill` launcher, plus a direct runtime that calls the SDK in the skill's own process. Nothing else of this system goes into the catalog: no dispatcher, wrapper, robot service, vision service, lease, verification or `contract` code. Why the study gives OpenClaw a catalog and not this system's design is in [project.md](../../../docs/project.md#running-the-skills-on-openclaw); the skill module split it builds on is in [skills.md](../../docs/skills.md).

The direct runtime is tested only against a fake SDK. Running the catalog on the robot is a supervised human check, not done yet ([roadmap](../../../docs/roadmap.md#pending-human-work)); until then everything it does on the robot is *unverified*.

## Generating the catalog

```bash
uv run python -m skills.openclaw                       # config.toml -> build/openclaw/
uv run python -m skills.openclaw --config PATH --out DIR
```

It prints the catalog's `skills` folder, the one OpenClaw's `skills.load.extraDirs` points at. The output folder is ignored by git (`build/`). The generator replaces a folder only if it holds a catalog (the marker file `.openclaw-catalog`); any other existing folder is an error.

The config file is read with `tomllib`, not through `dispatcher.config`, and must set `robot.network_interface` (the catalog only runs on the robot) and `robot.yolo_weights` (a relative path is resolved from the config file's folder, as the dispatcher does; [configuration.md](../../../docs/configuration.md)).

## The catalog

```
<out>/.openclaw-catalog
<out>/go2-skill              the launcher, executable, written by the generator
<out>/skills/__init__.py
<out>/skills/runtime/        the direct runtime, from skills/openclaw/runtime/, plus boxes.py and values.py
<out>/skills/<name>/SKILL.md the clean SKILL.md
<out>/skills/<name>/skill.py copied unchanged from skills/<name>/skill.py
<out>/skills/<name>/__init__.py, __main__.py   written by the generator; __main__ calls run_skill(name, body)
```

- **Clean `SKILL.md`.** Frontmatter `name` and `description` only, the same keys as the source `SKILL.md` (the description as a JSON string, which YAML reads). The body is the source's sections in template order, then `## Parameters` from the source `skill.toml` (one line per param: name, type, allowed values or range and unit, description; "Pass every parameter; none has a default.") and `## How to run`, one line: `go2-skill <name> '<JSON params>'`. The Effect and Limits of `walk` and `turn` come from the open-loop texts in `skills/openclaw/texts.py` instead of the source.
- **The launcher `go2-skill`** is a Python script whose shebang is the generator's interpreter (`sys.executable`, absolute; a path with whitespace fails the generator). It holds the catalog folder and the skill names: an unknown or missing name prints the usage and the names to stderr and exits 2; otherwise it puts the catalog first on `sys.path` and runs `skills.<name>` with `runpy` as `__main__`, so argv, stdout and the exit code are those of `python -m skills.<name>`. It works from any folder and through a symlink.
- **The direct runtime** has the same interface as `skills/runtime/` (`SkillOutcome`, `ErrorCode`, `YAW_SIGN`, `COCO_CLASSES`, `Velocity`, `move_toward`, `single_action`, `actions`, `detect`, `Detection`, `VisionError`) plus `run_skill(name, body)`. Its modules import each other relatively, so the same files work as `skills.openclaw.runtime` here and as `skills.runtime` in the catalog. `ErrorCode` holds only the codes it reports, each a value of `contract.schema.ErrorCode`.
- **`boxes.py`** is `services/vision/boxes.py` copied as a file, with its one `services.vision.protocol` import pointed at the runtime's own `DetectResult`. The generator fails if that import line is not found once.
- **`values.py`** is written by the generator; the repo's `runtime/values.py` holds placeholders with the same names and is never copied: `NETWORK_INTERFACE`, `YOLO_WEIGHTS` (absolute), `YAW_SIGN` and `COCO_CLASSES` (from `contract`), `MOVE_LIMITS`, per moving skill each number param's `skill.toml` maximum (`walk`: `distance_m`, `turn`: `angle_deg`), and this system's robot and detector values the runtime keeps, read as literals from their source files (`SOURCE_CONSTANTS` in `generate.py`): `CMD_PERIOD_S` and `SPORT_CLIENT_TIMEOUT_S` (`services/robot/protocol.py`), `STATE_WAIT_S` (`services/robot/state_store.py`), `SPORT_STATE_TOPIC`, `AVOID_SWITCH_WAIT_S` and the two posture thresholds (`services/robot/backends/real.py`), and `CAMERA_TIMEOUT_S`, `GRAB_ATTEMPTS`, `IMGSZ` and `CONF` (`RealDetector` in `services/vision/detectors/real.py`). A constant not found fails the generator.

## The direct runtime

Each catalog skill runs as `go2-skill <name> '<JSON params>'` in its own process, which initialises DDS on `NETWORK_INTERFACE` and calls the SDK itself, as the predecessor's scripts did. `run_skill(name, body)`:

1. Saves stdout for the result and sends fd 1 to stderr, so SDK prints never reach the JSON line. `SIGTERM` raises in the main thread, so a running move still sends `StopMove`.
2. Parses `argv[1]` as a JSON object. **No param checks** except the move limit: the skill's own code reads its params, and a missing, wrong or unknown param raises, which reports `exception`, never a silent default. The predecessor's checked no range and turned an unknown direction into `forward`; the dispatcher's validation and defaults stay a feature of this system.
3. **The move limit:** for a skill in `MOVE_LIMITS`, a param above its maximum (from `skill.toml`, shown in the clean `SKILL.md`; or NaN) fails with `motion_rejected` before anything touches DDS.
4. Reads `state_before`, runs the body, reads `state_after`, and prints one JSON line in the response schema of [contract.md](../../../contract/docs/contract.md#response-schema) (`schema_version` 2), then `os._exit` with 0 if ok, else 1. A failed state read goes into `state_error` and the skill goes on. Timing: the body's own keys, `state_ms` and `total_ms`.

Per skill:

- **`walk`, `turn`** (`move_toward`): timed open-loop motion at the skill's own speeds. **The avoidance guard** first: obstacle avoidance confirmed on (`SwitchGet`; if off, `SwitchSet(True)`, wait `AVOID_SWITCH_WAIT_S`, `SwitchGet` again) and `UseRemoteCommandFromApi(True)`, as the robot service does at its start ([robot.md](../../../services/robot/docs/robot.md#obstacle-avoidance)); otherwise `motion_rejected` and no `Move`. Then `Move` through the avoid client every `CMD_PERIOD_S` for the skill's nominal time (`round(nominal_s / CMD_PERIOD_S)` commands), then `StopMove` on the sport client. `UseRemoteCommandFromApi(False)` follows whatever happened, a refused guard included. The response has `closed_loop: false` and `walked_m` / `turned_deg` `null`, as the open-loop Limits text says, plus `duration_s` (commands sent × period) and `sdk_ret`; a non-zero `Move` or `StopMove` is `sdk_error`.
- **`sit`, `stand`, `stretch`** (`single_action`, `actions`): the same `SportClient` calls and settle waits as on this system; the first non-zero code is `sdk_error` naming the call.
- **`detect_object`** (`detect`): on every call, checks the weights file (`weights_missing`, never downloaded), loads YOLO (`timing.load_ms`), creates a `VideoClient` and grabs one frame (`CAMERA_TIMEOUT_S`, at most `GRAB_ATTEMPTS`; `camera_unavailable`, `bad_frame`), predicts at `IMGSZ` and `CONF`, and takes the target's most confident box (`timing.exec_ms`). `angle_deg` and `distance_m` come from the copied `boxes.py`, so the response keeps its schema ([vision.md](../../../services/vision/docs/vision.md#object-detection)). Any other failure is `detector_error`.
- **`wait`** (`wait`): a plain `time.sleep` for `seconds`, with no SDK call; the response has `waited_s` only. OpenClaw has no plans, so there is no `wake_on` ([loop-and-context.md](../../../dispatcher/docs/loop-and-context.md#design-decisions)): its agent can repeat `wait` and `detect_object` itself.
- **State** (`sdk.read_state`): a `rt/sportmodestate` message that arrived after the call, within `STATE_WAIT_S`, as the response's state fields that topic gives (`t`, `backend` `"real"`, `posture` by the robot's thresholds, `mode`, `gait_type`, `body_height`, `position`, `velocity`, `yaw_speed`, `imu_rpy`, `error_code`, `seq`). No `rt/utlidar/range_info`, so no `obstacle_m`.

The [supervised-operation rules](../../../docs/safety.md#supervised-operation-rules) apply unchanged. OpenClaw has no stop word wired to this system's [stop path](../../../docs/safety.md#the-stop-path), so the e-stop in hand is the only stop ([safety.md](../../../docs/safety.md#the-openclaw-catalog)).

## On OpenClaw's side

- **`go2-skill` on `PATH`**, once per catalog folder, on the computer that runs OpenClaw: `sudo ln -sf <out>/go2-skill /usr/local/bin/go2-skill`. OpenClaw's gateway service builds its own `PATH` with `/usr/local/bin` in it (`buildMinimalServicePath` in its source, read in a copy of the source, *unverified* on the lab's version), and its exec allowlist matches a bare command name only when the command is invoked through `PATH`, so the allowlist entry is the bare `go2-skill`. Whether a path-glob entry would match the symlink or its target is *unverified*.
- **OpenClaw's own folder holds all its configuration**, only on the computer that runs OpenClaw, not in this repository: the catalog path (`skills.load.extraDirs` pointing at the generated `skills` folder), a few workspace lines if the How to run lines are not enough, and the usual speed-ups (minimal tools with exec limited to `go2-skill`, low thinking, heartbeat off, a fresh session per task, caching on), each pinned and logged ([project.md](../../../docs/project.md#preparing-the-openclaw-2-comparison)).
- **OpenClaw gets only each skill's JSON line**, never this system's verification verdict: verification is one of the compared components.
- **Costs that stay on OpenClaw's side and are reported:** DDS init and a state subscription on every call, the detector load on every `detect_object`, the read of each `SKILL.md`, no verification and no param validation. Whether the detector load fits OpenClaw's exec `yieldMs` is measured on the robot.

The catalog imports only the standard library, the SDK (`unitree_sdk2py`, `cyclonedds`), the detector stack (`torch`, `ultralytics`, `cv2`, `numpy`) and its own modules, and reads no environment variable. In this repository, `skills.openclaw` has an exception in three import contracts and no other module imports it ([testing.md](../../../tests/docs/testing.md#import-boundaries)).

## Tests

`skills/openclaw/tests/` generates into a temporary folder from a temporary config, in the default suite so CI runs it, and checks: each `SKILL.md` frontmatter holds only `name` and `description`; each `skill.py` is unchanged; the values are written in and match the placeholder names; no generated module names `environ` or `getenv`; every import is standard library, SDK, detector stack (with `numpy`) or a module that exists in the catalog; the skill modules and `boxes.py` import on the catalog's runtime (a subprocess); the runtime's error codes are contract codes; the launcher rejects an unknown skill; the generator refuses a folder that is not a catalog; the open-loop texts name the speeds in `walk`'s and `turn`'s `skill.py`.

`test_runtime.py` runs each generated skill once through the launcher, from a folder outside the catalog, as a subprocess against a fake SDK and detector stack (`fake_sdk.py`, installed by a `sitecustomize` on `PYTHONPATH`, with `time.sleep` returning at once), and checks the response and the exact SDK calls: `walk` and `turn` send `Move` through the avoid client between the avoidance calls and `StopMove`; `sit`, `stand` and `stretch` make their calls; `detect_object` finds the fake's person; and the two guards and a missing param fail without a `Move`.

## Design decisions

- **The How to run line is one command on `PATH`, `go2-skill <name> '<JSON params>'`, and the launcher holds the interpreter and the catalog folder.** OpenClaw's exec allowlist checks every segment of a shell chain, so one plain command needs one allowlist entry and gives the model a short, obvious line. The launcher's shebang is the generator's own interpreter (`sys.executable`): the catalog needs the SDK and the detector stack, which the lab machine has in this repository's environment (`uv sync --extra robot --extra vision`). It puts the catalog first on `sys.path` because that environment also has this repository's own `skills` package installed, which `-m skills.<name>` from any other folder would run instead. Rejected: `cd <out> && <python> -m skills.<name>`, a chain the allowlist did not let through; `<python> -m skills.<name>` with no `cd`, which runs this system's skill; a bare `python3`, which depends on OpenClaw's `PATH` having those packages; a `[project.scripts]` entry, which would be this system's code and not the catalog's.
- **The network interface and weights path must be in the config file; the generator has no defaults.** Copying `dispatcher.config`'s defaults would let them drift, and the catalog only runs on the robot, where the config sets both.
- **The runtime source is a package in this repository, copied whole, with relative imports.** It is linted and type-checked like any module, and the catalog gets the files as written. The generated values are the one difference, kept in a separate module so the copy needs no rewriting.
- **The move limit is derived, not listed:** every number param with a maximum of a skill whose `skill.toml` has `moves = true`. A new moving skill gets its limit from its `skill.toml`.
- **The clean `SKILL.md` is still written, not copied, though the source `SKILL.md` holds the same two frontmatter keys** ([contract.md](../../contract/docs/contract.md#design-decisions)). `walk` and `turn` swap in the open-loop Effect and Limits, and every skill gets the `## Parameters` lines from its `skill.toml` and a `## How to run` line, so a copy would need a second step that edits it anyway. Rejected: writing the params by hand into each source `SKILL.md`, which this system's model would then read twice (catalog param lines and body).
- **The catalog is generated; this system's catalog is not.** `skills/` is already this system's catalog, and its `SKILL.md` and `skill.toml` files feed the registry hash and golden files; a generation step there would add a layer with no reader.
- **The direct runtime keeps this system's robot and detector values by reading them from their source files** (`SOURCE_CONSTANTS`), the way `boxes.py` is copied: the catalog cannot import `services`, and a copy in the runtime could drift from the values this system runs with. Rejected: copying the constants into the runtime by hand.
- **The two guards run in the runtime, not in a skill's code**, and never correct a value for the model: they protect people near the robot, so they are an advantage of neither system. The move limit runs in `run_skill` before the state reads, from `MOVE_LIMITS`, since a skill body cannot know its own `skill.toml`. The avoidance guard runs before each `walk` and `turn` only: avoidance acts on `Move`, and the actions run on the sport client as in this system. Each move hands the remote's commands back with `UseRemoteCommandFromApi(False)`, because no long-lived service is there to restore it. A failed guard is `motion_rejected`, the code this system uses for motion it refuses.
- **Open loop at the nominal time, with no start-ramp lead (`LEAD_S`):** the catalog does what the predecessor's `walk.py` did and what its open-loop texts say. This system's closed-loop stop ([robot.md](../../../services/robot/docs/robot.md#motion)) is its motion design, not part of the catalog.
