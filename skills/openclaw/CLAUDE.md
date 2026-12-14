# skills/openclaw/CLAUDE.md

The OpenClaw catalog generator (`generate.py`, `__main__.py`), the direct runtime it copies (`runtime/`) and the open-loop texts (`texts.py`). Owned by `openclaw-dev`; no other module imports this package. Repo-wide rules are in the root [CLAUDE.md](../../CLAUDE.md).

## Commands

```bash
uv run pytest skills/openclaw/tests -q                 # generator tests
uv run python -m skills.openclaw --config PATH --out DIR   # generate a catalog by hand (default: config.toml -> build/openclaw)
```

## Docs

| Doc | Covers |
|---|---|
| [openclaw.md](docs/openclaw.md) | The generator, the catalog layout, the direct runtime and its guards, the tests |
| [project.md](../../docs/project.md#running-the-skills-on-openclaw) | Why the study gives OpenClaw a generated catalog |
| [skills.md](../docs/skills.md) | The skill module split the catalog copies |

## Gotchas

- The runtime's modules import each other relatively: they run as `skills.openclaw.runtime` here and as `skills.runtime` in the catalog.
- `runtime/values.py` holds placeholders; the generator writes the catalog's copy. Keep the names in both in step (a test checks). The robot and detector constants come from their source files (`SOURCE_CONSTANTS`); renaming one there breaks the generator.
- `runtime/boxes.py` exists only in the catalog, so `vision.py` imports it inside `detect`.
- `tests/test_runtime.py` runs the catalog against `tests/fake_sdk.py`, installed by a `sitecustomize`; a new SDK call in the runtime needs a fake method there.
- The catalog imports nothing of `contract` or `services` and reads no environment variable; `boxes.py` is copied as a file, never imported.
- `texts.py` is model-facing text of the catalog; a skill's own `SKILL.md` stays with `skills-dev`.
- Never run the catalog on the robot unattended; test the runtime only against a fake SDK ([safety.md](../../docs/safety.md#supervised-operation-rules)).
