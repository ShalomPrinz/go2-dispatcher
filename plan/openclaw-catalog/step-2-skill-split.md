# Step 2: split each skill module

Read [README.md](README.md) first, then the plan in `docs/project.md`, bullet "Clean skill code".

Goal: each skill module (`skills/<name>/skill.py`) imports only `skills.runtime` and the standard library, so step 3 can copy it unchanged. Behaviour does not change: no `SKILL.md`, golden file or registry hash changes, and every existing test passes.

Target shape per skill:
- `skill.py`: the skill's speeds, direction mapping and `body`. The body asks the runtime for a move with velocity, nominal time and target only. The result type, error codes and the detector class list come from the `skills.runtime` interface.
- A settings module beside it: `POLICY`, the motion cap and lead time. It imports `skill.py` for speeds and nominal time, never the reverse, and hands the cap and lead time to this system's runtime through `run_skill`.
- `__init__` and `__main__` take `POLICY` from the settings module.
- A constant shared with the dispatcher, such as turn's `YAW_SIGN`, stays in `contract`; the generator writes its value in step 3.

Order (contract side first):
1. `contract-dev`: `contract.md` says where `POLICY` lives and that `uses_vision` is checked by the runtime's vision call instead of a `services.vision.client` global.
2. `dispatcher-dev`: the registry (`dispatcher/registry.py`) reads `POLICY` from the settings module and checks `uses_vision` the new way.
3. `skills-dev`: the runtime interface and the split of all six skills (`walk`, `turn`, `sit`, `stand`, `stretch`, `detect_object`); `skills.md` updated.
4. `tests-dev`: an import-linter contract in `pyproject.toml` that each `skills.<name>.skill` imports only `skills.runtime` (and the standard library); `testing.md` updated.

Done when all checks pass with goldens and hash unchanged. Then delete this file in the last commit.
