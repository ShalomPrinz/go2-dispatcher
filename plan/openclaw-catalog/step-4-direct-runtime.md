# Step 4: the direct runtime, then finish

Read [README.md](README.md) first, then the plan in `docs/project.md`, bullets "What the direct runtime does per skill", "No param checks" and "Two safety guards". Step 3 must be done.

Goal: the catalog's direct runtime calls the SDK in the skill's own process, as the predecessor's skills did.

1. `openclaw-dev`:
   - `walk`, `turn`: timed open-loop motion at the skill's speeds, then `StopMove`; response with `closed_loop: false`, `walked_m` / `turned_deg` `null`.
   - `sit`, `stand`, `stretch`: the same SDK actions and settle waits.
   - `detect_object`: load the detector and read one frame per call; `angle_deg` and `distance_m` from the copied box functions; same response schema.
   - `state_before` / `state_after` read in the process.
   - No param checks beyond the move limit; a missing or wrong param reports `exception`, never a silent default.
   - Guards: obstacle avoidance confirmed on before any move; a `walk` or `turn` beyond the `SKILL.md` maximum fails without moving.
   - Tests: each generated skill runs once against a fake SDK, including the two guards.
2. Owning docs, each by its owner: `vision.md` (detection in the skill process, `vision-dev`), `safety.md` (guards in the direct runtime, `skills-dev`).
3. Finish (main session, roadmap by `skills-dev`): shrink the plan subsection in `docs/project.md` to a pointer to the owning docs; remove the build item from the roadmap's "Before experiments" list; delete this file, `README.md` and the `plan/` folder.

Not in this step: running the catalog on the robot (supervised human check) and installing OpenClaw on the computer that runs it; its config stays out of the repo.
