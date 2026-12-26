# services/sdk/CLAUDE.md

The `sdk` package: the Unitree SDK and detector calls, and the rule for when a walk or turn is over, that the services and the generated OpenClaw catalog share. Owned by `robot-dev`; `vision` and the OpenClaw runtime only import it. Repo-wide rules are in the root [CLAUDE.md](../../CLAUDE.md).

## Commands

```bash
uv run pytest services/sdk -q                          # package unit tests only
uv run pytest -q services skills/openclaw              # after any change here: both systems use it
uv run lint-imports                                    # import contracts; must pass before a commit
```

## Docs

| Doc | Covers |
|---|---|
| [sdk.md](docs/sdk.md) | The package's modules, what each side adds, why the package is shared |
| [robot.md](../robot/docs/robot.md) | What the SDK calls do on the robot, the avoidance guard, state fields, the posture rule |
| [vision.md](../vision/docs/vision.md) | The camera grab, YOLO settings, angle and distance from a box |
| [openclaw.md](../../skills/openclaw/docs/openclaw.md) | The catalog that holds a copy of this package |

## Gotchas

- A change here changes both systems of the study. A change only one of them should get belongs in that system's caller ([sdk.md](docs/sdk.md#what-each-side-adds)).
- Import nothing of this repository but `services.sdk` with absolute imports, and read no environment variable: the modules run unchanged inside the catalog.
- `move.py` decides when the robot stops, on both systems: a change there is a change to the motion loop ([service.md](../robot/docs/service.md#robot-service)), tested in `services/robot/tests/unit/test_motion_loop.py`.
- Only `constants.py`, `result.py` and `target.py` may be imported by a client surface; any other new module here goes on the lists of the two client-surface contracts in `pyproject.toml` ([testing.md](../../tests/docs/testing.md#import-boundaries)).
- The real SDK cannot be run from an agent ([safety.md](../../docs/safety.md#supervised-operation-rules)); tests use fakes.
