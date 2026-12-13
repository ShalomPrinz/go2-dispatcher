# Step 1: the OpenClaw agent

Read [README.md](README.md) first, then the plan in `docs/project.md` ("Running the skills on OpenClaw").

Goal: a project agent that owns `skills/openclaw/`, so steps 3 and 4 can delegate to it.

1. `claude-config-dev`: add `.claude/agents/openclaw-dev.md`, modelled on `skills-dev.md`. Scope: everything under `skills/openclaw/` (generator, direct runtime, open-loop texts, its tests and docs). Its rules: the generated catalog imports nothing of `contract` or `services` and reads no environment variable; it never changes a skill's own module or `SKILL.md` (that is `skills-dev`); stub only, never the real backend.
2. `claude-config-dev`: add `"openclaw-dev": ["skills/openclaw/"]` to `.claude/ownership.json`. `skills-dev` owns `skills/`, so check how the ownership hook resolves a nested path and make the more specific owner win; add a test or a hook change if needed.
3. Main session: add `openclaw-dev` to the agent list under "Working pattern" in `CLAUDE.md`.

Done when the hook routes a path under `skills/openclaw/` to `openclaw-dev` and every other path under `skills/` to `skills-dev`. Then delete this file in the last commit.
