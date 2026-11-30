# Demo video

Scripts that cut a demo video of the Go2 following operator instructions. The robot footage plays beside a mock of the Telegram bot's chat, and the two stay in sync. The current edit is built from one tripod shot, `IMG_0957.MOV`, which is not in the repository. To make a new video from other footage or to another spec, keep the pipeline and replace the per-source tables (see [Making a new video](#making-a-new-video)).

Outputs, written to the repo root and never committed:

- `go2_demo_telegram.mp4`: the side-by-side video. The chat panel fills the left 640x1080 and the robot video is scaled to 1280x720 at x=640, y=180. It has music, a 3 s end hold and fades.
- `go2_demo.mp4`: the robot video alone, with titles inside the frame and no audio.

No model and no robot are run. The plans and bot messages are written by hand from the real catalog and the bot's real formats ([transcript.md](transcript.md)).

## Pipeline

| Step | Script | Reads | Writes | Time (12 cores, CPU) |
|---|---|---|---|---|
| 1. Shots | `render.py` | source video, `SHOTS` | `clips/<shot>.mp4` and caches in `clips/` | about 7 min for all shots, plus about 6 min once for the c7 robot matte |
| 2. Chat panel | `telegram_panel.py` | `EVENTS`, `ROBOT`, `dispatcher/transports/texts.py` | `telegram_panel.mp4` (640x1080) | about 1 min |
| 3a. Side-by-side | `compose.sh` | `clips/`, `telegram_panel.mp4`, `music/music.mp3` | `go2_demo_telegram.mp4` | about 20 s |
| 3b. Robot only | `assemble.sh` | `clips/` | `go2_demo.mp4` | under 1 min |

Commands are in [CLAUDE.md](CLAUDE.md). Run them from the repo root.

**`render.py`** renders each shot of `SHOTS` (source start, duration, speed, camera keys) to its own clip:

- It decodes with ffmpeg and tonemaps HDR HLG to SDR bt709 (`TM`).
- It blurs bystanders with YOLO person segmentation on a crop (`Blur`, `BLUR_ROI`). Only a person whose box centre lies in `DESK` is blurred, and the last mask is held on frames where detection misses.
- It can composite an object that was not in the shot (`Chair`), using two clean plates. A plate is the per-pixel median of one frame per second over a time range, which removes anything that moves. A MobileSAM robot matte keeps the robot in front of the object, and a HUD box marks the detection.
- It removes the tether cable from the floor outside the robot by replacing it with the gain-matched empty plate.
- It moves a smooth virtual camera: keyed crop centre and width, smoothstep easing, sub-pixel `cv2.warpAffine` with Lanczos.
- It grades the frames (`GRADE`) and encodes H.264 at CRF 14.

**`telegram_panel.py`** rebuilds the chat state at every frame from `EVENTS`, using the progress-message logic of `dispatcher/transports/telegram_progress.py` and the wording of `dispatcher/transports/texts.py`. It renders each distinct state once as HTML with headless Chrome, then composes the frames with Pillow (background, message list, header and input bar), fading in new bubbles and easing the scroll. `SHOW_FINAL = False` leaves out the end-of-task summary message the real bot sends; each task ends on the short Done line.

**`compose.sh`** and **`assemble.sh`** join the clips in `ORDER`, draw the titles and fades, and encode with bt709 tags. `compose.sh` overlays the panel and mixes the music (loudnorm -16 LUFS, AAC 192k).

## Making a new video

1. Watch the source and write down a timeline in source seconds: what the robot does, where people are, and stretches with no robot (for clean plates).
2. Replace `SHOTS`, `BLUR_ROI` and `DESK` in `render.py`. Drop or replace the `Chair` composite and its constants (`EMPTY_RANGES`, `CHAIR_RANGES`, `CHAIR_BOX`, `CHAIR_DX`, `FLOOR_Y`, `ROBOT_BOX0`, `HUD_FROM`). Set `DEMO_SRC` to the source file.
3. Render, then compute each shot's final-video time from its frame count. The panel and the titles depend on them.
4. Write the transcript: operator messages a little before the motion they trigger (0.5–0.6 s here), plans from `uv run go2 catalog`, and observations in the bot's format. Ok lines and Done lines go after the robot is still on screen.
5. Replace `EVENTS`, `ROBOT` (robot-line segments) and `N_FRAMES` in `telegram_panel.py`.
6. Set the same `ORDER` in `compose.sh` and `assemble.sh`, and edit the title texts.
7. Review on contact sheets (below), and check every claim on single frames.

For another layout or resolution, change `W`, `H` and the panel size in `telegram_panel.py`, and `VX`, `VY`, `VW`, `VH` in `compose.sh`.

## Pitfalls

- An HDR source must be tonemapped on every decode path (`TM` in `render.py`). Without it the image looks washed out.
- Put `-ss` before `-i` for a fast seek. Times read from 1 fps contact sheets can be off by about 1 s, so confirm a moment on single frames.
- Delete `clips/c7_robot.npy` whenever c7's `s`, `d` or `ROBOT_BOX0` change. Delete `clips/plate_*.png` whenever the plate ranges or the source change.
- Colour emoji do not draw in headless Chrome. The panel uses Twemoji SVGs from `fonts/twemoji/`, named by code point; a new emoji in the bot texts needs its SVG and an entry in the `EMOJI` pattern.
- A shot's playback speed changes on-screen durations but not the step durations shown in the chat (real seconds).
- Cable that tangles in the legs is inside the robot matte and cannot be removed by plate replacement. Frame the camera above it instead.
- The scripts need ffmpeg with `zscale`, `/usr/bin/google-chrome` and the DejaVu fonts (titles). `render.py` needs the `vision` extra.

## Review

Contact sheet of a whole video:

```bash
ffmpeg -i go2_demo_telegram.mp4 -vf "fps=2,scale=384:216,tile=6x10" -frames:v 1 sheet.jpg
```

For detail, crop the area of interest before scaling. To check sync, confirm that each operator message appears just before the motion it triggers.

## The current edit (example)

Source: `IMG_0957.MOV`, HDR HLG, HEVC 10-bit, 1920x1080, 30 fps, 415.4 s, static low tripod. Camera is the crop centre and width in source px (16:9).

| Shot | Source start | Duration | Speed | Camera (cx cy w) | On screen | Final time | Instruction |
|---|---|---|---|---|---|---|---|
| c1 | 281.0 | 7.0 | 2x | 1200 405 1440 | robot enters from the right; opening title | 0.00–3.50 | Walk forward 1 metre, then keep going another 2.5 metres. |
| c1b | 288.0 | 3.3 | 2x | 1340 315 1120 | steps in place | 3.50–5.13 | (same) |
| c2 | 312.0 | 9.4 | 2.5x | 1040→880, 495, 1760 | walks off to the left | 5.13–8.87 | (same) |
| c3 | 45.6 | 7.4 | 1.25x | 720 405 1440 | turns about 180° left, then walks | 8.87–14.77 | Turn around. |
| c4 | 13.6 | 5.9 | 2x | 560 365 1120 | lies down, stands up | 14.77–17.70 | Lie down, then stand back up. |
| c5 | 100.8 | 4.0 | 1.5x | 920 315 1120 | turns about 90° left | 17.70–20.37 | Turn left 90 degrees. |
| c7 | 106.5 | 11.5, cut at frame 271 | 1.25x | 885 225 800 → 830 198 704 | walks to the composited chair and stops; HUD box; end title | 20.37–29.40 | Find the chair and stop when you get to it. |

Total 29.40 s (882 frames); `go2_demo_telegram.mp4` adds the 3.0 s hold (32.40 s). [transcript.md](transcript.md) has every message and edit with its time, the plans and the robot-line values.

## Design decisions

- **Chat mock from the real bot texts.** `telegram_panel.py` imports `dispatcher.transports.texts`, so the chat matches the real bot's wording. Rejected: a screen recording of the real bot, which needs the paid API and the robot to repeat the run exactly.
- **HTML screenshots, once per chat state.** Chrome lays out text and bubbles the way a chat app does; rendering each distinct state once keeps the run to about a minute. Rejected: drawing bubbles with Pillow, which makes line wrapping and rich text hard.
- **Clean plates and mattes instead of re-shooting.** The object composite and cable removal come from stretches of the same static shot, so no new footage is needed. The cost is per-source constants in `render.py`.
- **Titles in the bands of the side-by-side video**, drawn at full-frame scale, so they stay sharp and never cover the robot or the HUD box.
- **Only the operator-visible flow is shown.** The model and robot are not run; plans and observations are plausible values in the real formats.

## Assets and licences

- `fonts/roboto-*.woff2`: Roboto, Apache License 2.0.
- `fonts/twemoji/*.svg`: Twemoji by Twitter, CC-BY 4.0.
- `music/music.mp3`: "Spring At Last" by HoliznaCC0, CC0 1.0.
- `yolov8m-seg.pt`, `mobile_sam.pt` (git-ignored): Ultralytics downloads them on first use.
