# Demo transcript: operator ↔ Go2 Dispatcher bot, synced to `go2_demo.mp4`

All times are final-video seconds of `go2_demo.mp4` (29.40 s, 30 fps). The plans and bot texts are built by hand
from the real catalog (`uv run go2 catalog`, registry hash 43111d1d40dab2d3) and the bot's real formats; no model
or robot was run. The footage is sped up 1.25x–2.5x, so the durations in the progress lines (real seconds) are
longer than the on-screen motion. That is expected.

## How the bot shows a task (from `dispatcher/transports/`)

**This video only:** the end-of-task summary message (`✅ Done: ...`, `Steps: ...`, one line per step) is omitted.
The short `✅ Done: ...` line in the newest progress message is the last bot message of each task. The real bot
sends the summary; the "Final message" blocks below show what it would say.

- The operator's message arrives. The bot replies `🔵 Working on it.` and then **edits that reply in place** as the
  task runs (progress message, round 1).
- Each model call after the first starts a **new** progress message (round 2, 3, ...), edited in place the same way.
- A progress message shows, in order: `🔵 <i>Thinking...</i>` (replaced by what follows), then the plan
  (`ℹ️ <b>Plan</b>`, a blank line, numbered calls), a blank line, then one line per step: `▶️ call` while it runs,
  replaced by `✅ call -> ok: observations (N.Ns)` when it ends. A plan that ends the task shows a single line
  instead: `✅ <b>Done</b>: message`.
- The newest progress message ends with a live robot line, for example
  `🟢 Robot: link up | standing | 0.30 m/s, turn 0 deg/s | obstacles m F 3.4 B - L 1.2 R 2.0`. It updates while
  the robot moves and leaves the message when the task ends.
- The task ends with a **new** message: `✅ <b>Done</b>: message`, a blank line, `Steps: N run, 0 failed`, then one
  line per step without the duration: `1. ✅ call -> ok: observations`.
- Observations shown: `walk` → `closed_loop, walked_m`; `turn` → `closed_loop, turned_deg`; `detect_object` →
  `object_found, position, distance_m, confidence`; `sit`, `stand` → none (`✅ sit() -> ok (2.3s)`).
- `<b>`/`<i>` are Telegram HTML: render them as bold/italic, never as tags. Chat timestamps can all read 14:02–14:03.

## 1. Walk in, then carry on (c1, c1b, c2: 0.00–8.87)

**Operator (0.10):** Walk forward 1 metre, then keep going another 2.5 metres.

On screen: empty floor until the robot walks in from the right (visible from 0.63), stops (still from 3.83,
measured) and stands (to 5.13), then walks on to the left and is still walking at the cut (5.13–8.87).

| Time | Bot (what changes) |
|---|---|
| 0.20 | reply sent: `🔵 Working on it.` |
| 0.25 | edited: `🔵 Thinking...` |
| 0.40 | edited: plan replaces Thinking (below) |
| 0.50 | step 1 starts: `▶️ walk(direction=forward, distance_m=1)` (robot enters 0.63) |
| 3.98 | step 1 ends: `✅ walk(direction=forward, distance_m=1) -> ok: closed_loop=true, walked_m=0.98 (6.6s)` (robot still from 3.83) |
| 5.05 | step 2 starts: `▶️ walk(direction=forward, distance_m=2.5)` (robot walks from 5.13) |
| 8.87 | step 2 ends: `✅ walk(direction=forward, distance_m=2.5) -> ok: closed_loop=true, walked_m=2.47 (9.4s)` (the robot never stops before the cut at 8.87, so ok lands on the cut) |
| 8.88 | new progress message (round 2): `🔵 Thinking...`, then 8.90: `✅ Done: Walked forward 1 m, then another 2.5 m (3.45 m in total).` |
| 8.91 | task ends: robot line leaves the progress message (final summary omitted in this video) |

Plan (round 1):

```
ℹ️ Plan

1. walk(direction=forward, distance_m=1)
2. walk(direction=forward, distance_m=2.5)
```

Final message (omitted in this video):

```
✅ Done: Walked forward 1 m, then another 2.5 m (3.45 m in total).

Steps: 2 run, 0 failed
1. ✅ walk(direction=forward, distance_m=1) -> ok: closed_loop=true, walked_m=0.98
2. ✅ walk(direction=forward, distance_m=2.5) -> ok: closed_loop=true, walked_m=2.47
```

## 2. Turn around (c3: 8.87–14.77)

**Operator (8.92):** Turn around.

On screen: the robot stands side-on, head to the left (8.87–9.55). It turns left through facing the camera (green
LED, about 10.3) until its head points right (about 11.3), then walks a short way to the right (11.67–13.00, measured) and stands still from 13.00.

| Time | Bot |
|---|---|
| 9.00 | reply: `🔵 Working on it.` |
| 9.05 | edited: `🔵 Thinking...` |
| 9.25 | edited: plan (below) |
| 9.40 | `▶️ turn(direction=left, angle_deg=180)` (turn starts 9.55) |
| 13.15 | `✅ turn(direction=left, angle_deg=180) -> ok: closed_loop=true, turned_deg=178 (4.7s)` (after the robot's last movement at 13.00; the plan has no walk, the robot line shows the footage's walk as 0.25 m/s) |
| 13.20 | round 2: `🔵 Thinking...`, then 13.38: `✅ Done: Turned around (178° to the left).` |
| 13.44 | task ends: robot line leaves the progress message (final summary omitted in this video) |

Plan:

```
ℹ️ Plan

1. turn(direction=left, angle_deg=180)
```

Final message (omitted in this video):

```
✅ Done: Turned around (178° to the left).

Steps: 1 run, 0 failed
1. ✅ turn(direction=left, angle_deg=180) -> ok: closed_loop=true, turned_deg=178
```

## 3. Lie down, then stand up (c4: 14.77–17.70)

**Operator (14.80):** Lie down, then stand back up.

On screen (measured): standing (14.77–15.20), lowers to the floor (15.20–16.23), lies still (16.23–16.97), stands
up (16.97–17.57), stands (to 17.70).

| Time | Bot |
|---|---|
| 14.88 | reply: `🔵 Working on it.` |
| 14.92 | edited: `🔵 Thinking...` |
| 15.05 | edited: plan (below) |
| 15.15 | `▶️ sit()` (body lowers from 15.35) |
| 16.38 | `✅ sit() -> ok (2.3s)` (robot line: `sitting`) |
| 16.85 | `▶️ stand()` (rises from 16.97) |
| 17.62 | `✅ stand() -> ok (1.6s)` (robot line: `standing`; still from 17.57) |
| 17.65 | round 2: `🔵 Thinking...`, then 17.72: `✅ Done: I lay down and stood back up.` |
| 17.75 | task ends: robot line leaves the progress message (final summary omitted in this video) |

Plan:

```
ℹ️ Plan

1. sit()
2. stand()
```

Final message (omitted in this video):

```
✅ Done: I lay down and stood back up.

Steps: 2 run, 0 failed
1. ✅ sit() -> ok
2. ✅ stand() -> ok
```

## 4. Turn left (c5: 17.70–20.37)

**Operator (17.78):** Turn left 90 degrees.

On screen (measured): side-on, head to the left (17.70–18.20), turns left until its back faces the camera
(18.20–19.65), small foot settling to 19.85, then stands still (to 20.37).

| Time | Bot |
|---|---|
| 17.86 | reply: `🔵 Working on it.` |
| 17.90 | edited: `🔵 Thinking...` |
| 18.02 | edited: plan (below) |
| 18.15 | `▶️ turn(direction=left, angle_deg=90)` (turn starts 18.20) |
| 19.70 | `✅ turn(direction=left, angle_deg=90) -> ok: closed_loop=true, turned_deg=91 (2.4s)` |
| 19.72 | round 2: `🔵 Thinking...`, then 19.76: `✅ Done: Turned left 91°.` |
| 19.78 | task ends: robot line leaves the progress message (final summary omitted in this video) |

Plan:

```
ℹ️ Plan

1. turn(direction=left, angle_deg=90)
```

Final message (omitted in this video):

```
✅ Done: Turned left 91°.

Steps: 1 run, 0 failed
1. ✅ turn(direction=left, angle_deg=90) -> ok: closed_loop=true, turned_deg=91
```

## 5. Find the chair and stop at it (c7: 20.37–29.40)

**Operator (19.80):** Find the chair and stop when you get to it.

On screen: the robot stands still (to 20.37), walks straight away to the chair (20.70–27.07, measured) and stops beside
it. The green "chair" detection box in the footage fades in at 25.09, before the robot stops (render.py `HUD_FROM`). End title from about 27.6.

The dispatcher looks first, walks `distance_m` minus 0.3 m (the catalog's approach rule: 3.1 − 0.3 = 2.8), then
looks again. `distance_m=0.74` is the closest value the detector reports ("0.74 m or closer: you are at the
object"), so the model ends the task.

| Time | Bot |
|---|---|
| 19.88 | reply: `🔵 Working on it.` |
| 19.92 | edited: `🔵 Thinking...` |
| 20.00 | edited: plan round 1: `1. detect_object(target=chair)` (with `replan_after: 1`, not shown) |
| 20.05 | `▶️ detect_object(target=chair)` |
| 20.20 | `✅ detect_object(target=chair) -> ok: object_found=true, position=center, distance_m=3.1, confidence=0.81 (0.6s)` |
| 20.24 | round 2 (new message): `🔵 Thinking...` |
| 20.30 | edited: plan `1. walk(direction=forward, distance_m=2.8)`, `2. detect_object(target=chair)` (one plan, two steps) |
| 20.34 | `▶️ walk(direction=forward, distance_m=2.8)` (robot walks from 20.70; robot line shows 0.30 m/s, F falling) |
| 27.22 | `✅ walk(direction=forward, distance_m=2.8) -> ok: closed_loop=true, walked_m=2.78 (8.4s)` (still from 27.07) |
| 27.26 | same message: `▶️ detect_object(target=chair)` |
| 27.40 | `✅ detect_object(target=chair) -> ok: object_found=true, position=left, distance_m=0.74, confidence=0.88 (0.5s)` |
| 27.45 | round 3 (new message): `🔵 Thinking...`, then 27.62: `✅ Done: I'm at the chair. It is 0.74 m or closer, on my left.` |
| 27.68 | task ends: robot line leaves the progress message (final summary omitted in this video) |

Plans:

```
ℹ️ Plan

1. detect_object(target=chair)
```

```
ℹ️ Plan

1. walk(direction=forward, distance_m=2.8)
2. detect_object(target=chair)
```

Final message (omitted in this video):

```
✅ Done: I'm at the chair. It is 0.74 m or closer, on my left.

Steps: 3 run, 0 failed
1. ✅ detect_object(target=chair) -> ok: object_found=true, position=center, distance_m=3.1, confidence=0.81
2. ✅ walk(direction=forward, distance_m=2.8) -> ok: closed_loop=true, walked_m=2.78
3. ✅ detect_object(target=chair) -> ok: object_found=true, position=left, distance_m=0.74, confidence=0.88
```

The chat then stays still until the end of the video (29.40).

## Robot line values (newest progress message only)

Use these, updated about once a second while a step runs (the bot throttles edits to 1/s; for the video, smoother
updates are fine):

- Still, standing: `🟢 Robot: link up | standing | 0.00 m/s, turn 0 deg/s | obstacles m F 3.4 B - L 1.2 R 2.0`
- Walking: `... | standing | 0.30 m/s, turn 0 deg/s | ...` with F shrinking (task 5: from 3.4 to 0.9).
- Turning: `... | standing | 0.00 m/s, turn 57 deg/s | ...`
- Lying: `... | sitting | 0.00 m/s, turn 0 deg/s | ...`
