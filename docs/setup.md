# Setup

Installing the project on a development machine (stub only) and on the lab machine (real robot), and checking that the install works. Config keys are in [configuration.md](configuration.md); operating the system is in [running.md](running.md).

## Prerequisites

- Linux (the process lock uses `fcntl.flock`, and skills run in their own process groups).
- Python **3.10** (`requires-python = ">=3.10,<3.11"`; see [design decisions](#design-decisions)). `uv` can install it for you.
- `git`.
- An Anthropic API key, for `run` and `go2 bot`. You do not need one for `catalog`, `state`, `--reset-stub` or the test suite.
- A Telegram bot token, for `go2 bot` only ([running.md](running.md#setup)).
- For the real robot (lab machine only): a Unitree Go2 EDU on a wired network interface and the YOLO weights file.

## Install `uv`

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Or see <https://docs.astral.sh/uv/getting-started/installation/>. Check with `uv --version`.

## Development / stub machine

```bash
git clone <repo-url> go2-dispatcher
cd go2-dispatcher
uv sync                    # core + dev dependencies; enough for the stub and the tests
```

This creates `.venv/` from `uv.lock`. Stub mode and the default tests need no SDK, no robot and no network.

## Lab machine (real robot)

These steps have been run on the lab machine: `uv sync --extra robot --extra vision` installs both extras with Python 3.10.12, and the real backend has run on the robot from it ([robot.md](../services/robot/docs/robot.md)).

### 1. Robot and vision extras

```bash
cd go2-dispatcher
uv sync --extra robot --extra vision
```

- `robot`: `unitree_sdk2py` (from the `unitree_sdk2_python` git repository), which pulls in `cyclonedds` itself.
- `vision`: `ultralytics`, `opencv-python`, `numpy`.

**Fallback.** If the `robot` extra cannot be resolved or built on a machine, install the SDK by hand into the project environment, then sync without removing it:

```bash
git clone https://github.com/unitreerobotics/unitree_sdk2_python
uv pip install -e ./unitree_sdk2_python
uv sync --inexact --extra vision
```

### 2. Network interface

Connect the robot by Ethernet and find the interface name:

```bash
ip a
```

Look for the wired interface on the robot's subnet (usually `192.168.123.x`; the robot is `192.168.123.161`). Its name is something like `enp0s31f6` or `eth0`. Put it in the config:

```toml
[robot]
backend = "real"
network_interface = "enp0s31f6"
```

The interface is never hardcoded. With `backend = "real"`, a blank `network_interface` is a config error.

### 3. YOLO weights

`detect_object` never downloads weights. After `uv sync --extra robot --extra vision`, fetch them once:

```bash
uv run go2 fetch-weights
```

It reads `robot.yolo_weights` (default `models/yolo26s.pt` relative to the base dir; `models/` is gitignored), downloads exactly that file, and skips it if it already exists.

`yolo26s` needs ultralytics 8.4.0 or later (the lock file pins it). If the file is missing, `detect_object` returns the error `weights_missing`.

### Troubleshooting

**`Could not locate cyclonedds`.** The SDK depends on `cyclonedds==0.10.2`, which has prebuilt wheels only for Python 3.10 on x86-64. Elsewhere it compiles against a CycloneDDS C install: build release `0.10.x` from <https://github.com/eclipse-cyclonedds/cyclonedds>, set `CYCLONEDDS_HOME` to its install prefix in your shell profile, and rerun `uv sync`.

## Configuration and secrets

```bash
cp config.example.toml config.toml
cp .env.example .env
```

Edit `.env` (in the same folder as `config.toml`):

```
ANTHROPIC_API_KEY=sk-ant-...
TELEGRAM_BOT_TOKEN=123456789:AA...
```

`config.toml` and `.env` are gitignored. Every key, the `.env` rules and path resolution are in [configuration.md](configuration.md). Before changing `llm.model`, read [llm.md](../dispatcher/docs/llm.md): the request is shaped for Sonnet 5.5's parameter restrictions.

## Verify

```bash
uv run go2 catalog          # prints system text, catalog, tool schema, registry hash; no key needed
uv run go2 state            # stub: prints a JSON state with "backend": "stub"
uv run go2 run "turn left 90 degrees, then tell me if you see a chair"
uv run pytest                        # all default tests pass with no key, robot or network
```

The `run` command needs the API key for the configured `llm.provider` (`ANTHROPIC_API_KEY` or `OPENROUTER_API_KEY`). Its run log is written under `logs/<provider>/<backend>/` ([run-log.md](../dispatcher/docs/run-log.md)).

On the lab machine, with the robot on and standing, check the real backend:

```bash
uv run go2 --backend real state     # should return within about 1 s
```

(or set `backend = "real"` in `config.toml`). Read [safety.md](safety.md), then work through the supervised robot checklist in [robot.md](../services/robot/docs/robot.md#supervised-robot-checklist) before running real tasks.

## Design decisions

- **Python 3.10 only.** `unitree_sdk2py` pins `cyclonedds==0.10.2`, which ships a prebuilt wheel only for Python 3.10 on x86-64; any other version needs a CycloneDDS C build on every machine. CI tests 3.10 only, so the tested version is the one the lab machine runs. Rejected: allowing 3.11 as well, which would add a CI job for a version the robot setup cannot use without that build. `tomli` covers TOML parsing on 3.10. The lab machine runs 3.10.12; pinning the patch version is pending ([roadmap.md](roadmap.md#pending-human-work)).
- **The robot packages are a locked optional extra, not a manual install.** `uv lock` works with the `robot` extra on the development machine (WSL2, Python 3.10, no CycloneDDS installed): `unitree_sdk2py` resolves from git and its `cyclonedds` dependency from PyPI, so `uv.lock` pins the robot packages too and the lab machine installs from the same lock as everyone else. The worry was that locking would fail on machines without CycloneDDS; it did not. The manual install stays documented as a fallback for a machine where the extra cannot be resolved or built.
- **`cyclonedds` is not listed in the `robot` extra.** The project never imports it; the SDK declares and pins it, and `uv.lock` records the version. Building the C library is a troubleshooting step, not a setup step, because the Python 3.10 x86-64 wheel needs none.
- **`robot` and `vision` are optional extras**, so the core install, stub mode and the default tests need no SDK, CycloneDDS or vision libraries ([architecture.md](architecture.md#design-decisions)).
