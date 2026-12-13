# OpenClaw catalog

`skills/openclaw/` generates the skill catalog OpenClaw 2 runs in the study: one folder per skill with a clean `SKILL.md` and the skill's own `skill.py`, plus a direct runtime that calls the SDK in the skill's own process. Nothing else of this system goes into the catalog. Why the catalog is built this way, and what the direct runtime does per skill, is the plan in [project.md](../../../docs/project.md#running-the-skills-on-openclaw-proposal); the skill module split it builds on is in [skills.md](../../docs/skills.md).

The direct runtime is a placeholder: its motion, vision and `run_skill` calls raise `NotImplementedError` until it is built ([roadmap](../../../docs/roadmap.md#before-experiments)).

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
<out>/skills/__init__.py
<out>/skills/runtime/        the direct runtime, from skills/openclaw/runtime/, plus boxes.py and values.py
<out>/skills/<name>/SKILL.md the clean SKILL.md
<out>/skills/<name>/skill.py copied unchanged from skills/<name>/skill.py
<out>/skills/<name>/__init__.py, __main__.py   written by the generator; __main__ calls run_skill(name, body)
```

- **Clean `SKILL.md`.** Frontmatter `name` and `description` only (the description as a JSON string, which YAML reads). The body is the source's sections in template order, then `## Parameters` (one line per param: name, type, allowed values or range and unit, description; "Pass every parameter; none has a default.") and `## How to run`, one line: `cd <out> && <python> -m skills.<name> '<JSON params>'`. The Effect and Limits of `walk` and `turn` come from the open-loop texts in `skills/openclaw/texts.py` instead of the source.
- **The direct runtime** has the same interface as `skills/runtime/` (`SkillOutcome`, `ErrorCode`, `YAW_SIGN`, `COCO_CLASSES`, `Velocity`, `move_toward`, `single_action`, `actions`, `detect`, `Detection`, `VisionError`) plus `run_skill(name, body)`. Its modules import each other relatively, so the same files work as `skills.openclaw.runtime` here and as `skills.runtime` in the catalog. `ErrorCode` holds only the codes it reports, each a value of `contract.schema.ErrorCode`.
- **`boxes.py`** is `services/vision/boxes.py` copied as a file, with its one `services.vision.protocol` import pointed at the runtime's own `DetectResult`. The generator fails if that import line is not found once.
- **`values.py`** is written by the generator; the repo's `runtime/values.py` holds placeholders with the same names and is never copied: `NETWORK_INTERFACE`, `YOLO_WEIGHTS` (absolute), `YAW_SIGN` and `COCO_CLASSES` (from `contract`), and `MOVE_LIMITS`, per moving skill each number param's `SKILL.md` maximum (`walk`: `distance_m`, `turn`: `angle_deg`).

The catalog imports only the standard library, the SDK (`unitree_sdk2py`, `cyclonedds`), the detector stack (`torch`, `ultralytics`, `cv2`) and its own modules, and reads no environment variable. In this repository, `skills.openclaw` has an exception in three import contracts and no other module imports it ([testing.md](../../../tests/docs/testing.md#import-boundaries)).

## Tests

`skills/openclaw/tests/` generates into a temporary folder from a temporary config and checks: each `SKILL.md` frontmatter holds only `name` and `description`; each `skill.py` is unchanged; the values are written in and match the placeholder names; no generated module names `environ` or `getenv`; every import is standard library, SDK, detector stack or a module that exists in the catalog; the skill modules and `boxes.py` import on the catalog's runtime (a subprocess); the runtime's error codes are contract codes; the generator refuses a folder that is not a catalog.

## Design decisions

- **The How to run line names the generator's own interpreter (`sys.executable`) and the output folder, both absolute.** The catalog needs the SDK and the detector stack, which the lab machine has in this repository's environment (`uv sync --extra robot --extra vision`), so generating there gives OpenClaw a command that runs as written. Rejected: a bare `python3`, which depends on OpenClaw's `PATH` having those packages.
- **The network interface and weights path must be in the config file; the generator has no defaults.** Copying `dispatcher.config`'s defaults would let them drift, and the catalog only runs on the robot, where the config sets both.
- **The runtime source is a package in this repository, copied whole, with relative imports.** It is linted and type-checked like any module, and the catalog gets the files as written. The generated values are the one difference, kept in a separate module so the copy needs no rewriting.
- **The move limit is derived, not listed:** every number param with a maximum of a skill whose frontmatter has `moves: true`. A new moving skill gets its limit from its `SKILL.md`.
