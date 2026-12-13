# Step 3: the catalog generator

Read [README.md](README.md) first, then the plan in `docs/project.md`. Steps 1 and 2 must be done.

Goal: `skills/openclaw/` generates the OpenClaw catalog from `skills/` into a git-ignored build folder. This step builds the generator with a placeholder direct runtime; step 4 fills in the runtime.

1. `openclaw-dev`:
   - The generator: one folder per skill with a clean `SKILL.md` (frontmatter `name` and `description` only; params as a plain body section with no defaults; one "How to run" line; Effect and Limits of `walk` and `turn` taken from open-loop texts kept in `skills/openclaw/`; the rest of the body copied), the skill's `skill.py` unchanged, the catalog's own `__init__` and `__main__`, and the direct runtime in place of `skills/runtime/`.
   - Values written in at generation: network interface and detector weights path (config file read with `tomllib`, not `dispatcher.config`), each skill's move limit (the `SKILL.md` maximum), shared constants such as `YAW_SIGN`.
   - `services/vision/boxes.py` copied as a file, not imported.
   - Tests in the default suite: generate into a temporary folder; each frontmatter holds only `name` and `description`; no generated module reads the environment; the catalog imports only the standard library, the SDK, the detector stack and its own modules.
   - A doc in `skills/openclaw/docs/` and a folder `CLAUDE.md` (commands, doc table, gotchas).
2. `tests-dev`: in `pyproject.toml`, exceptions for `skills.openclaw` only in three contracts (the skills contract, "Only the vision service imports the detector stack", the SKILL.md parser contract), and a new contract that no other module imports `skills.openclaw`; `testing.md` updated.
3. Main session: add the build folder to `.gitignore`.

Done when the generator runs in the default suite and CI. Then delete this file in the last commit.
