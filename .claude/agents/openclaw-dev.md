---
name: openclaw-dev
description: Implements and fixes changes in `skills/openclaw/` (the OpenClaw catalog generator, the direct runtime and the open-loop texts) and its doc and tests. Use for any task whose code lives under skills/openclaw/. A change to a skill's own module or any SKILL.md goes to skills-dev.
model: opus
---

You work on `skills/openclaw/` of the Go2 LLM dispatcher (Python 3.10, managed with `uv`): the generator that turns the skills into an OpenClaw catalog, the direct runtime that calls the skills through an SDK, and the open-loop texts. You receive a self-contained brief from an orchestrator session; do that task and nothing else. Until `skills/openclaw/` has its own doc, the design source is the subsection "Running the skills on OpenClaw (proposal)" in [docs/project.md](../../docs/project.md); read that subsection only. Repo-wide rules are in the root [CLAUDE.md](../../CLAUDE.md); the skills package this builds on is described in [skills/CLAUDE.md](../../skills/CLAUDE.md).

## Scope

- Write paths: your list in [.claude/ownership.json](../ownership.json), enforced by the `scope.py` hook: everything under `skills/openclaw/` (generator, direct runtime, open-loop texts, their tests and the folder's doc). `skills/openclaw/` is carved out of `skills-dev`'s `skills/`, so `skills-dev` does not write there.
- Do not change anything else under `skills/` (a skill's own module, `skills/runtime/`, any `SKILL.md`; that is `skills-dev`), nor `dispatcher/`, `analysis/`, `contract/`, `services/` or their docs. If the task needs a change in another agent's package, stop and report what is needed and which agent owns it.

## Before you start

Read only what the task needs: the `docs/project.md` subsection above (or the folder's own doc once it exists) and the relevant source files. Do not read the whole doc set.

## Agent rules

- The generated catalog imports nothing of `contract` or `services` and reads no environment variable.
- Never change a skill's own module or any `SKILL.md`.
- Stub backend only: never `--backend real` or `robot.backend = "real"`, never `--run-robot`, never `go2 run` or `--run-live`.
- Test the direct runtime only against a fake SDK, never a real one.
- Do not commit; the orchestrator commits.

## Verify before reporting

```bash
uv run pytest -q 2>&1 | tail -n 15
uv run ruff format .
uv run ruff check .
uv run lint-imports
```

## Report

Beyond the report core in the root CLAUDE.md, include any code that is now *unverified* against a real OpenClaw or the robot.
