# OpenClaw catalog build: instructions (throwaway)

Planning files for building the approved plan in [docs/project.md](../../docs/project.md#running-the-skills-on-openclaw-proposal), one code session per step. They are not documentation: nothing in the repo may link to them, and they are deleted when the build is done.

## How to run a step

1. Start a code session on the branch that holds this folder. Give it the step file as the prompt, plus this file.
2. Do only the steps before it that are done: a step file that still exists is not done. Steps run in number order.
3. Follow [CLAUDE.md](../../CLAUDE.md): the main session orchestrates, delegates each change to the owning agent per `.claude/ownership.json` with the `delegate` skill, runs the reviewer before each commit and commits with the `git-commit` skill. When a step touches several agents, run them in the order the step gives (the side that defines the contract first).
4. The plan in `docs/project.md` is the source of truth for the design. If the code shows the plan cannot work as written, stop and ask the user before changing the design (CLAUDE.md: ask before an architecture decision).

## Rules for every step

- Safety: stub backend only. No `--backend real`, no `--run-robot` tests, no `go2 run` or `--run-live`. The direct runtime is tested only against a fake SDK; running the catalog on the robot is a supervised human check.
- Docs follow code in the same commit: as a part of the plan is built, it moves into its owning doc (listed at the end of the plan), with its design decisions there.
- Checks before each commit: `uv run ruff format .`, `uv run ruff check .`, `uv run lint-imports`, `uv run basedpyright <changed files>`, `uv run pytest -q`.
- Fixed texts: the skill split must not change any `SKILL.md`, the golden files or the registry hash. If one changes, stop and report.

## When a step is done

- Delete that step's file in the step's last commit.
- The last step also deletes this file and the `plan/` folder, removes the build item from the roadmap's "Before experiments" list (the roadmap's usual handling: the result lives in the owning docs), and shrinks the plan subsection in `docs/project.md` to a pointer.
- Only `docs/roadmap.md` is persistent among the planning records; these files are throwaway.
