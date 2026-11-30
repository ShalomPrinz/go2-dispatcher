"""Render the mock Telegram chat panel for the demo video (tools/demo_video/transcript.md).

Run from the repo root: uv run python tools/demo_video/telegram_panel.py
Writes tools/demo_video/telegram_panel.mp4 (640x1080, 30 fps, 882 frames). Each distinct chat state is
rendered once with headless Chrome (transparent message list); frames are composed with Pillow and piped to ffmpeg.
"""

from __future__ import annotations

import html
import json
import re
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image

from dispatcher.transports import texts

HERE = Path(__file__).resolve().parent
WORK = HERE / "clips" / "telegram"
FONTS = HERE / "fonts"
OUT = HERE / "telegram_panel.mp4"
CHROME = "/usr/bin/google-chrome"

W, H = 640, 1080
FPS, N_FRAMES = 30, 882
HEADER_H, INPUT_H = 100, 88
VIEW_TOP, VIEW_BOTTOM = HEADER_H, H - INPUT_H
CLOCK0 = 14 * 3600 + 2 * 60 + 45  # chat clock at video time 0 (14:02:45)
FADE_S = 0.25
SCROLL_K = 0.3  # per-frame share of the remaining scroll distance; retargets without stalling
MIN_HOLD_S = 0.12  # a bot state shown shorter than this is merged into the next one (no 1-3 frame flashes)
ROBOT_STEP_S = 0.5  # robot line refresh in the video (the bot throttles to 1/s)
SHOW_FINAL = False  # this cut omits the end-of-task summary; the short Done line ends each task


def h(text: str) -> str:
    return html.escape(text, quote=False)


# --- chat model: mirrors dispatcher/transports/telegram_progress.py ----------------------------------------------


@dataclass
class Msg:
    mid: int
    side: str  # "out" operator, "in" bot
    t_sent: float
    body: str
    edited: bool = False
    first: str | None = None  # the text it was sent with; any later change marks it edited

    def settle(self) -> None:
        if self.first is None:
            self.first = self.body
        elif self.body != self.first:
            self.edited = True


@dataclass
class Round:
    msg: Msg
    lines: list[str] = field(default_factory=list)
    plan_end: int | None = None
    pending: str | None = None


@dataclass
class Chat:
    msgs: list[Msg] = field(default_factory=list)
    rounds: list[Round] = field(default_factory=list)
    robot_on: bool = False

    def add(self, side: str, t: float, body: str) -> Msg:
        m = Msg(len(self.msgs), side, t, body)
        self.msgs.append(m)
        return m


def round_text(r: Round, robot: str | None) -> str:
    lines = r.lines + ([r.pending] if r.pending is not None else [])
    if r.plan_end is not None and len(lines) > r.plan_end:
        lines.insert(r.plan_end, "")
    if robot is None and not lines:
        return texts.WORKING
    return "\n".join((lines or [texts.WORKING]) + ([robot] if robot is not None else []))


def final_text(message: str, steps: list[str]) -> str:
    head = [texts.TELEGRAM_OUTCOMES["DONE"].format(message=h(message)), ""]
    head.append(texts.STEPS_LINE.format(run=len(steps), failed=0))
    body = [f"{i}. " + texts.PROGRESS_STEP_OK.format(step=h(s)) for i, s in enumerate(steps, 1)]
    return "\n".join(head + body)


# --- the transcript as events --------------------------------------------------------------------------------------

WALK1, WALK25 = "walk(direction=forward, distance_m=1)", "walk(direction=forward, distance_m=2.5)"
TURN180 = "turn(direction=left, angle_deg=180)"
TURN90L, WALK28 = "turn(direction=left, angle_deg=90)", "walk(direction=forward, distance_m=2.8)"
DETECT = "detect_object(target=chair)"
OBS_W1, OBS_W25 = "ok: closed_loop=true, walked_m=0.98", "ok: closed_loop=true, walked_m=2.47"
OBS_T180 = "ok: closed_loop=true, turned_deg=178"
OBS_T90, OBS_W28 = "ok: closed_loop=true, turned_deg=91", "ok: closed_loop=true, walked_m=2.78"
OBS_D1 = "ok: object_found=true, position=center, distance_m=3.1, confidence=0.81"
OBS_D2 = "ok: object_found=true, position=left, distance_m=0.74, confidence=0.88"
DONE1 = "Walked forward 1 m, then another 2.5 m (3.45 m in total)."
DONE2 = "Turned around (178° to the left)."
DONE3 = "I lay down and stood back up."
DONE4 = "Turned left 91°."
DONE5 = "I'm at the chair. It is 0.74 m or closer, on my left."

EVENTS: list[tuple] = [
    # 1. walk in, then carry on
    (0.10, "op", "Walk forward 1 metre, then keep going another 2.5 metres."),
    (0.20, "reply"),
    (0.25, "think"),
    (0.40, "plan", [WALK1, WALK25]),
    (0.50, "start", WALK1),
    (3.98, "end", WALK1, OBS_W1, 6.6),
    (5.05, "start", WALK25),
    (8.87, "end", WALK25, OBS_W25, 9.4),
    (8.88, "think"),
    (8.90, "done", DONE1),
    (8.91, "final", DONE1, [f"{WALK1} -> {OBS_W1}", f"{WALK25} -> {OBS_W25}"]),
    # 2. turn around, then walk
    (8.92, "op", "Turn around."),
    (9.00, "reply"),
    (9.05, "think"),
    (9.25, "plan", [TURN180]),
    (9.40, "start", TURN180),
    (13.15, "end", TURN180, OBS_T180, 4.7),
    (13.20, "think"),
    (13.38, "done", DONE2),
    (13.44, "final", DONE2, [f"{TURN180} -> {OBS_T180}"]),
    # 3. lie down, then stand up
    (14.80, "op", "Lie down, then stand back up."),
    (14.88, "reply"),
    (14.92, "think"),
    (15.05, "plan", ["sit()", "stand()"]),
    (15.15, "start", "sit()"),
    (16.38, "end", "sit()", "ok", 2.3),
    (16.85, "start", "stand()"),
    (17.62, "end", "stand()", "ok", 1.6),
    (17.65, "think"),
    (17.72, "done", DONE3),
    (17.75, "final", DONE3, ["sit() -> ok", "stand() -> ok"]),
    # 4. turn left
    (17.78, "op", "Turn left 90 degrees."),
    (17.86, "reply"),
    (17.90, "think"),
    (18.02, "plan", [TURN90L]),
    (18.15, "start", TURN90L),
    (19.70, "end", TURN90L, OBS_T90, 2.4),
    (19.72, "think"),
    (19.76, "done", DONE4),
    (19.78, "final", DONE4, [f"{TURN90L} -> {OBS_T90}"]),
    # 5. find the chair and stop at it
    (19.80, "op", "Find the chair and stop when you get to it."),
    (19.88, "reply"),
    (19.92, "think"),
    (20.00, "plan", [DETECT]),
    (20.05, "start", DETECT),
    (20.20, "end", DETECT, OBS_D1, 0.6),
    (20.24, "think"),
    (20.30, "plan", [WALK28, DETECT]),
    (20.34, "start", WALK28),
    (27.22, "end", WALK28, OBS_W28, 8.4),
    (27.26, "start", DETECT),
    (27.40, "end", DETECT, OBS_D2, 0.5),
    (27.45, "think"),
    (27.62, "done", DONE5),
    (27.68, "final", DONE5, [f"{DETECT} -> {OBS_D1}", f"{WALK28} -> {OBS_W28}", f"{DETECT} -> {OBS_D2}"]),
]

# robot line segments: (t0, t1, posture, speed m/s, turn deg/s, F0, F1, B, L, R); F moves linearly from F0 to F1
STILL = ("standing", 0.0, 0, 3.4, 3.4, None, 1.2, 2.0)
ROBOT: list[tuple] = [  # motion spans measured on go2_demo.mp4 frames
    (0.0, 0.63, "standing", 0.0, 0, 4.6, 4.6, None, 1.2, 2.0),
    (0.63, 3.83, "standing", 0.30, 0, 4.6, 3.6, None, 1.2, 2.0),
    (3.83, 5.13, "standing", 0.0, 0, 3.6, 3.6, None, 1.2, 2.0),
    (5.13, 8.87, "standing", 0.30, 0, 3.6, 1.1, None, 1.2, 2.0),
    (8.87, 9.40, *STILL),
    (9.40, 11.67, "standing", 0.0, 57, 3.4, 3.4, None, 1.2, 2.0),
    (11.67, 13.00, "standing", 0.25, 0, None, None, 3.4, 2.0, 1.2),
    (13.00, 14.77, "standing", 0.0, 0, None, None, 3.7, 2.0, 1.2),
    (14.77, 15.20, *STILL),
    (15.20, 16.23, "standing", 0.0, 0, 3.4, 3.4, None, 1.2, 2.0),
    (16.23, 17.50, "sitting", 0.0, 0, 3.4, 3.4, None, 1.2, 2.0),
    (17.50, 18.20, *STILL),
    (18.20, 19.65, "standing", 0.0, 57, 3.4, 3.4, None, 1.2, 2.0),
    (19.65, 19.80, "standing", 0.0, 0, 1.2, 1.2, 2.0, None, 3.4),
    (19.80, 20.70, *STILL),
    (20.70, 27.07, "standing", 0.30, 0, 3.4, 0.9, None, 1.2, 2.0),
    (27.07, 99.0, "standing", 0.0, 0, 0.9, 0.9, None, 1.2, 2.0),
]


def _m(v: float | None) -> str:
    return "-" if v is None else f"{v:.1f}"


def robot_line(t: float) -> str:
    """Same format as telegram_progress.robot_line."""
    for t0, t1, posture, speed, turn, f0, f1, b, left, right in ROBOT:
        if t0 <= t < t1:
            f = f0 if f0 is None or f1 is None else f0 + (f1 - f0) * (t - t0) / (t1 - t0)
            obstacles = f"obstacles m F {_m(f)} B {_m(b)} L {_m(left)} R {_m(right)}"
            return " | ".join(["🟢 Robot: link up", posture, f"{speed:.2f} m/s, turn {turn:.0f} deg/s", obstacles])
    raise ValueError(t)


def shown_events(events: list[tuple]) -> list[tuple]:
    """EVENTS as shown: the last round's Thinking lands with its Done, and a bot event followed within MIN_HOLD_S
    moves to the next event's time (only ever later, so ok/Done stay after the robot stops; operator times fixed).
    The bot's 1/s edit throttle merges such states the same way."""
    out = [list(e) for e in events]
    for i in range(len(out) - 1):
        if out[i][1] == "think" and out[i + 1][1] == "done":
            out[i][0] = out[i + 1][0]
    for i in range(len(out) - 2, -1, -1):
        if out[i][1] != "op" and out[i + 1][0] - out[i][0] < MIN_HOLD_S:
            out[i][0] = out[i + 1][0]
    return [tuple(e) for e in out]


SHOWN_EVENTS = shown_events(EVENTS)


def chat_at(t: float) -> Chat:
    """The chat as it stands at video time ``t``."""
    chat = Chat()
    for ev in SHOWN_EVENTS:
        te, kind, *args = ev
        if te > t + 1e-9:
            break
        if kind == "op":
            chat.add("out", te, h(args[0])).settle()
            chat.rounds = []
        elif kind == "reply":
            chat.rounds = [Round(chat.add("in", te, texts.WORKING))]
            chat.robot_on = False
        elif kind == "think":
            if chat.rounds[-1].lines or chat.rounds[-1].pending:  # every call after the first: a new message
                chat.rounds[-1].pending = None
                chat.rounds.append(Round(chat.add("in", te, "")))
            chat.rounds[-1].pending = texts.PROGRESS_THINKING
            chat.robot_on = True
        elif kind == "plan":
            r = chat.rounds[-1]
            add = [texts.PROGRESS_PLAN, ""] + [
                texts.PROGRESS_PLAN_STEP.format(i=i, call=h(c)) for i, c in enumerate(args[0], 1)
            ]
            r.lines += add
            r.plan_end = len(r.lines)
            r.pending = None
        elif kind == "start":
            chat.rounds[-1].pending = texts.PROGRESS_STEP_RUNNING.format(call=h(args[0]))
        elif kind == "end":
            call, obs, secs = args
            line = texts.PROGRESS_STEP_OK.format(step=h(f"{call} -> {obs}"))
            chat.rounds[-1].lines.append(line + texts.PROGRESS_DURATION.format(seconds=secs))
            chat.rounds[-1].pending = None
        elif kind == "done":
            chat.rounds[-1].lines.append(texts.PROGRESS_PLAN_DONE.format(message=h(args[0])))
            chat.rounds[-1].pending = None
        elif kind == "final":
            chat.robot_on = False
            for r in chat.rounds:
                r.msg.body = round_text(r, None)
                r.msg.settle()
            if SHOW_FINAL:
                chat.add("in", te, final_text(args[0], args[1])).settle()
            chat.rounds = []
            continue
        # progress messages: every round's text, the robot line on the newest only
        for i, r in enumerate(chat.rounds):
            last = i == len(chat.rounds) - 1
            robot = robot_line(int(t / ROBOT_STEP_S) * ROBOT_STEP_S + 1e-6) if chat.robot_on and last else None
            r.msg.body = round_text(r, robot)
            r.msg.settle()
    # robot line refreshes between events
    if chat.rounds and chat.robot_on:
        r = chat.rounds[-1]
        new = round_text(r, robot_line(int(t / ROBOT_STEP_S) * ROBOT_STEP_S + 1e-6))
        if new != r.msg.body:
            r.msg.body = new
            r.msg.settle()
    return chat


# --- HTML ----------------------------------------------------------------------------------------------------------

FONT_CSS = f"""
@font-face {{ font-family: Rob; font-weight: 400; src: url({(FONTS / "roboto-400.woff2").as_uri()}); }}
@font-face {{ font-family: Rob; font-weight: 400; font-style: italic;
  src: url({(FONTS / "roboto-400i.woff2").as_uri()}); }}
@font-face {{ font-family: Rob; font-weight: 500; src: url({(FONTS / "roboto-500.woff2").as_uri()}); }}
@font-face {{ font-family: Rob; font-weight: 700; src: url({(FONTS / "roboto-700.woff2").as_uri()}); }}
"""

BASE_CSS = """
html, body { margin: 0; padding: 0; background: transparent; }
body { font-family: Rob, 'DejaVu Sans', sans-serif; -webkit-font-smoothing: antialiased; }
"""

LIST_CSS = """
#list { width: 640px; padding: 14px 0 12px; box-sizing: border-box; }
.chip { margin: 0 auto 14px; width: max-content; padding: 4px 14px; border-radius: 16px; color: #fff;
  font-size: 19px; font-weight: 500; background: rgba(48, 82, 56, 0.42); }
.row { display: flex; padding: 0 12px; margin-top: 4px; }
.row.gap { margin-top: 12px; }
.row.out { justify-content: flex-end; }
.bubble { position: relative; max-width: 528px; padding: 8px 14px 8px 15px; border-radius: 18px;
  font-size: 23px; line-height: 30px; color: #000; white-space: pre-wrap; overflow-wrap: anywhere;
  box-shadow: 0 1px 1.5px rgba(16, 40, 20, 0.22); }
.in .bubble { background: #fff; }
.out .bubble { background: #e2fdcf; }
.in.tail .bubble { border-bottom-left-radius: 4px; }
.out.tail .bubble { border-bottom-right-radius: 4px; }
.tl { position: absolute; bottom: 0; width: 13px; height: 20px; }
.in .tl { left: -9px; } .out .tl { right: -9px; }
.name { display: block; font-weight: 500; font-size: 20px; line-height: 26px; color: #3a9a3a; }
.sp { display: inline-block; height: 1px; }
.meta { position: absolute; right: 12px; bottom: 5px; font-size: 16px; line-height: 18px; white-space: nowrap;
  display: flex; align-items: center; gap: 4px; }
.in .meta { color: #a2acb0; } .out .meta { color: #5fae5a; }
b { font-weight: 700; } i { font-style: italic; }
.emo { width: 25px; height: 25px; vertical-align: -5px; margin: 0 1px; }
"""

TAIL_IN = (
    '<svg class="tl" viewBox="0 0 13 20"><path d="M13 0 V20 H2 C0.5 20 0 18.6 1.2 17.6 '
    'C7 13 12 9 13 0 Z" fill="#fff"/></svg>'
)
TAIL_OUT = (
    '<svg class="tl" viewBox="0 0 13 20"><path d="M0 0 V20 H11 C12.5 20 13 18.6 11.8 17.6 '
    'C6 13 1 9 0 0 Z" fill="#e2fdcf"/></svg>'
)
TICKS = (
    '<svg width="22" height="14" viewBox="0 0 22 14"><path d="M1.5 7.5 L5 11 L12.5 2.5 M8.5 9.5 L10 11 '
    'L17.5 2.5" stroke="#4fae4e" stroke-width="1.9" fill="none" stroke-linecap="round" '
    'stroke-linejoin="round"/></svg>'
)


EMOJI = re.compile("([\U0001f535\u2705\u25b6\u2139\U0001f7e2])\ufe0f?")  # drawn as Twemoji images


def emoji_html(body: str) -> str:
    return EMOJI.sub(
        lambda m: f'<img class="emo" src="{(FONTS / "twemoji" / f"{ord(m.group(1)):x}.svg").as_uri()}">', body
    )


def clock(t: float) -> str:
    s = int(CLOCK0 + t)
    return f"{s // 3600:02d}:{s // 60 % 60:02d}"


def bubble_html(m: Msg, tail: bool, gap: bool) -> str:
    meta = ("edited " if m.edited else "") + clock(m.t_sent)
    meta_html = f"<span>{meta}</span>" + (TICKS if m.side == "out" else "")
    spacer_w = len(meta) * 8.4 + (30 if m.side == "out" else 0) + 10
    name = '<span class="name">You</span>' if m.side == "out" else ""
    cls = " ".join(["row", m.side] + (["tail"] if tail else []) + (["gap"] if gap else []))
    tl = (TAIL_OUT if m.side == "out" else TAIL_IN) if tail else ""
    return (
        f'<div class="{cls}" id="m{m.mid}"><div class="bubble">{tl}{name}{emoji_html(m.body)}'
        f'<span class="sp" style="width:{spacer_w:.0f}px"></span><span class="meta">{meta_html}</span>'
        "</div></div>"
    )


MEASURE_JS = """
document.fonts.ready.then(() => {
  const r = {};
  document.querySelectorAll('.row').forEach(e => { const b = e.getBoundingClientRect();
    r[e.id] = [Math.floor(b.top), Math.ceil(b.bottom)]; });
  r.height = Math.ceil(document.getElementById('list').getBoundingClientRect().bottom);
  document.body.insertAdjacentHTML('beforeend', '<pre id="out">' + JSON.stringify(r) + '</pre>');
});
"""


def list_html(chat: Chat) -> str:
    rows = []
    for i, m in enumerate(chat.msgs):
        nxt = chat.msgs[i + 1] if i + 1 < len(chat.msgs) else None
        prev = chat.msgs[i - 1] if i > 0 else None
        rows.append(bubble_html(m, nxt is None or nxt.side != m.side, prev is not None and prev.side != m.side))
    return (
        f"<!doctype html><html><head><meta charset='utf-8'><style>{FONT_CSS}{BASE_CSS}{LIST_CSS}</style>"
        f"</head><body><div id='list'><div class='chip'>Today</div>{''.join(rows)}</div>"
        f"<script>{MEASURE_JS}</script></body></html>"
    )


AVATAR = """<svg width="62" height="62" viewBox="0 0 62 62">
<defs><linearGradient id="g" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#72c7f0"/>
<stop offset="1" stop-color="#3f8fd8"/></linearGradient></defs>
<circle cx="31" cy="31" r="31" fill="url(#g)"/>
<line x1="31" y1="12" x2="31" y2="19" stroke="#fff" stroke-width="2.6" stroke-linecap="round"/>
<circle cx="31" cy="11" r="3" fill="#fff"/>
<rect x="15" y="19" width="32" height="24" rx="7" fill="#fff"/>
<rect x="11" y="26" width="4" height="10" rx="2" fill="#fff"/><rect x="47" y="26" width="4" height="10" rx="2"
 fill="#fff"/>
<circle cx="24.5" cy="30" r="3.6" fill="#3f8fd8"/><circle cx="37.5" cy="30" r="3.6" fill="#3f8fd8"/>
<rect x="24" y="36.5" width="14" height="2.6" rx="1.3" fill="#3f8fd8"/>
<rect x="21" y="45" width="20" height="5" rx="2.5" fill="#fff"/></svg>"""

FRAME_HTML = f"""<!doctype html><html><head><meta charset="utf-8"><style>{FONT_CSS}{BASE_CSS}
body {{ width: 640px; height: 1080px; position: relative; overflow: hidden; }}
.hdr {{ position: absolute; left: 0; top: 0; width: 640px; height: {HEADER_H}px; background: #517da2;
  display: flex; align-items: center; box-shadow: 0 2px 4px rgba(0,0,0,0.18); }}
.back {{ margin: 0 14px 0 20px; }}
.title {{ margin-left: 16px; color: #fff; }}
.title .n {{ font-size: 28px; font-weight: 500; line-height: 34px; }}
.title .s {{ font-size: 20px; color: #d4e3f1; line-height: 26px; }}
.dots {{ margin-left: auto; margin-right: 22px; }}
.inp {{ position: absolute; left: 0; bottom: 0; width: 640px; height: {INPUT_H}px; background: #fff;
  display: flex; align-items: center; box-shadow: 0 -1px 3px rgba(0,0,0,0.12); }}
.ph {{ font-size: 26px; color: #9aa3a8; margin-left: 18px; }}
.ic {{ margin-left: 22px; }} .ic2 {{ margin-left: auto; margin-right: 22px; }} .ic3 {{ margin-right: 24px; }}
</style></head><body>
<div class="hdr">
 <svg class="back" width="28" height="28" viewBox="0 0 28 28"><path d="M25 14 H4 M13 4 L3 14 L13 24" stroke="#fff"
  stroke-width="3" fill="none" stroke-linecap="round" stroke-linejoin="round"/></svg>
 {AVATAR}
 <div class="title"><div class="n">Go2 Dispatcher</div><div class="s">bot</div></div>
 <svg class="dots" width="8" height="30" viewBox="0 0 8 30"><circle cx="4" cy="4" r="3.2" fill="#fff"/>
  <circle cx="4" cy="15" r="3.2" fill="#fff"/><circle cx="4" cy="26" r="3.2" fill="#fff"/></svg>
</div>
<div class="inp">
 <svg class="ic" width="34" height="34" viewBox="0 0 34 34"><circle cx="17" cy="17" r="14" stroke="#8f9aa0"
  stroke-width="2.6" fill="none"/><circle cx="12" cy="14" r="2" fill="#8f9aa0"/><circle cx="22" cy="14" r="2"
  fill="#8f9aa0"/><path d="M10.5 20 C13 25 21 25 23.5 20" stroke="#8f9aa0" stroke-width="2.6" fill="none"
  stroke-linecap="round"/></svg>
 <div class="ph">Message</div>
 <svg class="ic2" width="32" height="34" viewBox="0 0 32 34"><path d="M24 15 L14 25 C11 28 6.5 28 4.5 25.5
  C2.5 23 3 19.5 5.5 17 L17 5.5 C19 3.5 22 3.5 23.8 5.3 C25.6 7.1 25.6 10 23.6 12 L12.5 23 C11.4 24.1 9.8 24.1 8.9
  23.2 C8 22.3 8 20.8 9.1 19.7 L18.5 10.3" stroke="#8f9aa0" stroke-width="2.6" fill="none" stroke-linecap="round"
  transform="rotate(10 16 17)"/></svg>
 <svg class="ic3" width="26" height="36" viewBox="0 0 26 36"><rect x="7" y="2" width="12" height="21" rx="6"
  fill="#8f9aa0"/><path d="M2.5 17 C2.5 24 7 28 13 28 C19 28 23.5 24 23.5 17 M13 28 V34" stroke="#8f9aa0"
  stroke-width="2.6" fill="none" stroke-linecap="round"/></svg>
</div></body></html>"""

BG_HTML = """<!doctype html><html><head><style>
html, body { margin: 0; width: 640px; height: 1080px; overflow: hidden; }
body { background:
  radial-gradient(circle at 18% 22%, rgba(255,255,220,0.55), rgba(255,255,220,0) 42%),
  radial-gradient(circle at 85% 60%, rgba(120,190,150,0.55), rgba(120,190,150,0) 48%),
  radial-gradient(circle at 25% 90%, rgba(170,205,120,0.6), rgba(170,205,120,0) 45%),
  linear-gradient(160deg, #d3e4a6 0%, #a8cf9c 45%, #8cc0a6 100%); }
svg { position: absolute; left: 0; top: 0; }
</style></head><body><svg width="640" height="1080">
<defs><pattern id="p" width="92" height="92" patternUnits="userSpaceOnUse">
<circle cx="14" cy="16" r="5" fill="none" stroke="#2f5d33" stroke-opacity="0.06" stroke-width="2"/>
<path d="M50 10 l8 8 m0 -8 l-8 8" stroke="#2f5d33" stroke-opacity="0.055" stroke-width="2"/>
<rect x="60" y="56" width="12" height="12" rx="3" fill="none" stroke="#2f5d33" stroke-opacity="0.055"
 stroke-width="2"/>
<path d="M18 62 q6 -10 12 0 t12 0" fill="none" stroke="#2f5d33" stroke-opacity="0.055" stroke-width="2"/>
</pattern></defs><rect width="640" height="1080" fill="url(#p)"/></svg></body></html>"""


# --- Chrome ----------------------------------------------------------------------------------------------------------


def chrome(args: list[str], url: str) -> str:
    with tempfile.TemporaryDirectory() as prof:
        cmd = [
            CHROME,
            "--headless",
            "--hide-scrollbars",
            "--allow-file-access-from-files",
            "--disable-gpu",
            "--virtual-time-budget=4000",
            "--force-device-scale-factor=1",
            f"--user-data-dir={prof}",
            *args,
            url,
        ]
        return subprocess.run(cmd, capture_output=True, text=True, check=True).stdout


def screenshot(page: Path, png: Path, height: int, transparent: bool = True) -> None:
    extra = ["--default-background-color=00000000"] if transparent else []
    chrome([f"--window-size={W},{height}", f"--screenshot={png}", *extra], page.as_uri())
    if not png.exists():
        raise RuntimeError(f"no screenshot for {page}")


def render_state(key: int, page_html: str) -> dict:
    page = WORK / f"s{key:03d}.html"
    page.write_text(page_html)
    dom = chrome([f"--window-size={W},1080", "--dump-dom"], page.as_uri())
    m = re.search(r"<pre id=\"out\">(\{.*?\})</pre>", dom)
    if not m:
        raise RuntimeError(f"no layout for state {key}")
    layout = json.loads(html.unescape(m.group(1)))
    png = WORK / f"s{key:03d}.png"
    screenshot(page, png, layout["height"])
    return layout


# --- frames ----------------------------------------------------------------------------------------------------------


def ease(x: float) -> float:
    x = min(max(x, 0.0), 1.0)
    return 1 - (1 - x) ** 3


def main() -> None:
    if WORK.exists():
        shutil.rmtree(WORK)
    WORK.mkdir(parents=True)

    times = [i / FPS for i in range(N_FRAMES)]
    chats = [chat_at(t) for t in times]
    pages = [list_html(c) for c in chats]
    keys: dict[str, int] = {}
    frame_key = [keys.setdefault(p, len(keys)) for p in pages]
    print(f"{len(keys)} distinct chat states")

    (WORK / "bg.html").write_text(BG_HTML)
    (WORK / "frame.html").write_text(FRAME_HTML)
    with ThreadPoolExecutor(8) as pool:
        fb = pool.submit(screenshot, WORK / "bg.html", WORK / "bg.png", H, False)
        ff = pool.submit(screenshot, WORK / "frame.html", WORK / "frame.png", H)
        layouts = list(pool.map(lambda kv: render_state(kv[1], kv[0]), keys.items()))
        fb.result()
        ff.result()

    bg = Image.open(WORK / "bg.png").convert("RGBA")
    overlay = Image.open(WORK / "frame.png").convert("RGBA")
    layers = [Image.open(WORK / f"s{k:03d}.png").convert("RGBA") for k in range(len(keys))]

    cmd = [
        "ffmpeg",
        "-y",
        "-loglevel",
        "error",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        f"{W}x{H}",
        "-r",
        str(FPS),
        "-i",
        "-",
        "-frames:v",
        str(N_FRAMES),
        "-an",
        "-vf",
        "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p",
        "-c:v",
        "libx264",
        "-preset",
        "slow",
        "-crf",
        "14",
        "-tune",
        "animation",
        "-colorspace",
        "bt709",
        "-color_primaries",
        "bt709",
        "-color_trc",
        "bt709",
        "-color_range",
        "tv",
        "-movflags",
        "+faststart",
        str(OUT),
    ]
    enc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    assert enc.stdin is not None

    shown_h = float(layouts[frame_key[0]]["height"])
    for t, chat, k in zip(times, chats, frame_key, strict=True):
        layout, layer = layouts[k], layers[k]
        target = float(layout["height"])
        shown_h += (target - shown_h) * SCROLL_K
        if abs(target - shown_h) < 2:
            shown_h = target
        layer = layer.copy()
        for m in chat.msgs:  # fade in new bubbles
            a = (t - m.t_sent) / FADE_S
            if a < 1:
                top, bottom = layout[f"m{m.mid}"]
                box = (0, max(top - 2, 0), W, min(bottom + 4, layer.height))
                region = layer.crop(box)
                fade = ease(a)
                alpha = region.getchannel("A").point([int(v * fade) for v in range(256)])
                region.putalpha(alpha)
                layer.paste(region, box)
        frame = bg.copy()
        y = round(VIEW_BOTTOM - shown_h)
        top_cut = max(0, VIEW_TOP - y)
        visible = layer.crop((0, top_cut, W, min(layer.height, top_cut + VIEW_BOTTOM - max(y, VIEW_TOP))))
        frame.alpha_composite(visible, (0, max(y, VIEW_TOP)))
        frame.alpha_composite(overlay)
        enc.stdin.write(frame.convert("RGB").tobytes())
    enc.stdin.close()
    if enc.wait() != 0:
        raise RuntimeError("ffmpeg failed")
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
