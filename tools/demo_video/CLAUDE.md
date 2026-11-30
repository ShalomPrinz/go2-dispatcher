# tools/demo_video

Demo video scripts, owned by the `video-editor` agent. Not a package: nothing imports it and it has no tests.

## Commands (repo root)

```bash
uv run --extra vision python tools/demo_video/render.py [shot ...]   # shots to clips/; DEMO_SRC=<video> picks the source
uv run python tools/demo_video/telegram_panel.py                     # chat panel to telegram_panel.mp4
bash tools/demo_video/compose.sh                                     # side-by-side -> go2_demo_telegram.mp4
bash tools/demo_video/assemble.sh                                    # robot only -> go2_demo.mp4
ffmpeg -i go2_demo_telegram.mp4 -vf "fps=2,scale=384:216,tile=6x10" -frames:v 1 sheet.jpg   # contact sheet
```

## Docs

| Doc | Owns |
|---|---|
| [README.md](README.md) | Pipeline, how to make a new video, pitfalls, review, the current edit, design decisions, asset licences |
| [transcript.md](transcript.md) | The current edit's operator and bot messages with final-video times, plans, observations, robot-line values |

## Gotchas

- Source videos, clips, weights and the output MP4s are git-ignored and stay out of commits.
- Never run `go2 run`, `--run-live` or the real backend to make a video; the chat is built by hand from the real texts.
- Blur bystanders or cut them out; never show a person's face.
- After changing a shot, recompute the final-video times and update `EVENTS`, `ROBOT` and `N_FRAMES` in `telegram_panel.py`, `ORDER` in both shell scripts, and `transcript.md`.
