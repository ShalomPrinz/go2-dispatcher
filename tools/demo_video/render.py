"""Renders demo shots to clips/<name>.mp4: tonemap (ffmpeg), person blur (YOLO seg),
chair composite (c7), smooth virtual camera (sub-pixel warp), grade + encode (ffmpeg).

Usage (repo root): [DEMO_SRC=path/to/source.mov] uv run --extra vision python tools/demo_video/render.py [shot ...]
DEMO_SRC defaults to IMG_0957.MOV at the repo root; SHOTS and the coordinates below are specific to that file.
"""

import os
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import cv2
import numpy as np

HERE = Path(__file__).resolve().parent
SRC = Path(os.environ.get("DEMO_SRC", HERE.parents[1] / "IMG_0957.MOV"))
OUT = HERE / "clips"
SEG = HERE / "yolov8m-seg.pt"
W, H, FPS = 1920, 1080, 30
TM = (
    "zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,tonemap=hable:desat=0,"
    "zscale=t=bt709:m=bt709:r=tv,format=bgr24"
)
GRADE = "eq=contrast=1.06:saturation=1.22:gamma=0.98,colorbalance=rm=0.03:bm=-0.02,vignette=angle=PI/9"

# Shot: start s, source dur s, speed, camera keys [(u in 0..1 of output, cx, cy, crop width)], extras.
SHOTS = {
    "c1": dict(s=281.0, d=7.0, sp=2.0, cam=[(0, 1200, 405, 1440)]),  # enters from the right; title
    "c1b": dict(s=288.0, d=3.3, sp=2.0, cam=[(0, 1340, 315, 1120)]),  # marches in place; turns from 291.4
    "c2": dict(s=312.0, d=9.4, sp=2.5, cam=[(0, 1040, 495, 1760), (1, 880, 495, 1760)]),  # walks off left
    "c3": dict(s=45.6, d=7.4, sp=1.25, cam=[(0, 720, 405, 1440)]),  # turns to camera, walks
    "c4": dict(s=13.6, d=5.9, sp=2.0, cam=[(0, 560, 365, 1120)]),  # lies down, stands up
    "c5": dict(s=100.8, d=4.0, sp=1.5, cam=[(0, 920, 315, 1120)]),  # turns to face camera
    # walks to the (composited) chair and stops; end title. Bottom edge stays above the cable heap at the feet.
    "c7": dict(
        s=106.5,
        d=11.5,
        sp=1.25,
        chair=True,
        frames=271,  # cut before the robot starts turning (clip frame 271)
        cam=[(0, 885, 225, 800), (0.5, 830, 198, 704), (1, 830, 198, 704)],
    ),
}

# Person blur: the model sees BLUR_ROI; only a person whose box centre is in DESK (the woman) is blurred.
BLUR_ROI = (1280, 0, 1920, 480)  # x0 y0 x1 y1
DESK = (1480, 80, 1720, 330)

# Chair composite (source px): plate ranges (s), chair box in the chair plate, horizontal shift.
EMPTY_RANGES = [(61, 79)]  # no robot, no cable on the floor
CHAIR_RANGES = [(188, 280)]  # chair alone
CHAIR_BOX = (540, 40, 880, 420)  # x0 y0 x1 y1
CHAIR_DX = 60
FLOOR_Y = 335  # floor starts below this row
ROBOT_BOX0 = (620, 60, 1150, 720)  # c7 first frame: robot box prompt
HUD_FROM = 115.3  # source s: robot has stopped (final 27.07 s); box with the second detect_object (27.40 s)


def decode(start, dur):
    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-ss",
        str(start),
        "-t",
        str(dur),
        "-i",
        str(SRC),
        "-an",
        "-vf",
        TM,
        "-f",
        "rawvideo",
        "-pix_fmt",
        "bgr24",
        "-",
    ]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, bufsize=W * H * 3 * 2)
    n = W * H * 3
    while True:
        buf = p.stdout.read(n)
        if len(buf) < n:
            break
        yield np.frombuffer(buf, np.uint8).reshape(H, W, 3)
    p.wait()


def ease(x):
    x = min(max(x, 0.0), 1.0)
    return x * x * (3 - 2 * x)


def camera(keys, u):
    if len(keys) == 1 or u <= keys[0][0]:
        return keys[0][1:]
    for a, b in zip(keys, keys[1:], strict=False):
        if u <= b[0]:
            k = ease((u - a[0]) / (b[0] - a[0]))
            return tuple(pa + (pb - pa) * k for pa, pb in zip(a[1:], b[1:], strict=True))
    return keys[-1][1:]


def warp(frame, cx, cy, cw):
    ch = cw * H / W
    cx = min(max(cx, cw / 2), W - cw / 2)
    cy = min(max(cy, ch / 2), H - ch / 2)
    s = W / cw
    m = np.float32([[s, 0, W / 2 - s * cx], [0, s, H / 2 - s * cy]])
    return cv2.warpAffine(frame, m, (W, H), flags=cv2.INTER_LANCZOS4, borderMode=cv2.BORDER_REFLECT)


class Blur:
    """Blurs only the woman at the desk near the right edge; holds her last mask when a frame misses."""

    def __init__(self):
        import torch
        from ultralytics import YOLO

        torch.set_num_threads(4)
        cv2.setNumThreads(2)
        self.model = YOLO(str(SEG))
        self.m = None

    def __call__(self, f):
        m = self.detect(f)
        if m is not None:
            self.m = m
        return self.apply(f, self.m)

    def detect(self, f):
        x0, y0, x1, y1 = BLUR_ROI
        r = self.model(f[y0:y1, x0:x1], classes=[0], imgsz=640, conf=0.1, verbose=False)[0]
        if r.masks is None:
            return None
        best = None
        for poly, box, conf in zip(r.masks.xy, r.boxes.xyxy.cpu().numpy(), r.boxes.conf.cpu().numpy(), strict=True):
            cx, cy = x0 + (box[0] + box[2]) / 2, y0 + (box[1] + box[3]) / 2
            inside = DESK[0] <= cx <= DESK[2] and DESK[1] <= cy <= DESK[3]
            if inside and len(poly) >= 3 and (best is None or conf > best[0]):
                best = (conf, poly)
        if best is None:
            return None
        m = np.zeros((H, W), np.uint8)
        cv2.fillPoly(m, [(best[1] + [x0, y0]).astype(np.int32)], 255)
        return cv2.dilate(m, np.ones((15, 15), np.uint8))

    @staticmethod
    def apply(f, m):
        if m is None:
            return f
        a = cv2.GaussianBlur(m, (31, 31), 0).astype(np.float32)[..., None] / 255
        small = cv2.resize(f, (W // 24, H // 24), interpolation=cv2.INTER_AREA)
        bl = cv2.GaussianBlur(cv2.resize(small, (W, H), interpolation=cv2.INTER_LINEAR), (0, 0), 8)
        return (f * (1 - a) + bl * a).astype(np.uint8)


def plate(name, ranges):
    """Temporal median of one frame per second over ranges: removes anything that moves (robot, cable)."""
    path = OUT / f"plate_{name}.png"
    if not path.exists():
        fr = [f.copy() for a, b in ranges for j, f in enumerate(decode(a, b - a)) if j % FPS == 0]
        cv2.imwrite(str(path), np.median(np.stack(fr), axis=0).astype(np.uint8))
    return cv2.imread(str(path))


def robot_masks(sh):
    """Per source frame robot matte (MobileSAM, box prompt tracked from the previous mask); cached."""
    path = OUT / "c7_robot.npy"
    if not path.exists():
        import torch
        from ultralytics import SAM

        torch.set_num_threads(12)
        sam, box, ms = SAM(str(HERE / "mobile_sam.pt")), np.array(ROBOT_BOX0), []
        for f in decode(sh["s"], sh["d"]):
            mk = sam(f, bboxes=[box.tolist()], verbose=False)[0].masks.data[0].cpu().numpy().astype(np.uint8)
            _, _, st, _ = cv2.connectedComponentsWithStats(mk)
            x, y, w, h = st[1 + np.argmax(st[1:, cv2.CC_STAT_AREA]), :4]
            box = np.array([x - 25, y - 25, x + w + 25, y + h + 25])
            ms.append(np.packbits(mk))
        np.save(path, np.stack(ms))
    return np.load(path)


class Chair:
    """Composites the chair (from the chair plate) behind the robot, removes floor cable, draws the HUD."""

    def __init__(self, sh):
        self.e = plate("empty", EMPTY_RANGES).astype(np.float32)
        c = plate("chair", CHAIR_RANGES)
        x0, y0, x1, y1 = CHAIR_BOX
        d = cv2.absdiff(c[y0:y1, x0:x1], self.e[y0:y1, x0:x1].astype(np.uint8)).max(axis=2)
        m = cv2.morphologyEx(
            (d > 22).astype(np.uint8), cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))
        )
        n, lab, st, _ = cv2.connectedComponentsWithStats(m)
        keep = np.zeros_like(m)
        for i in range(1, n):  # chair parts only: drops the shadow blob on the floor below the wheels
            if st[i, cv2.CC_STAT_AREA] > 150 and y0 + st[i, cv2.CC_STAT_TOP] < 380:
                keep[lab == i] = 1
        cs, hier = cv2.findContours(keep, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
        for k, cn in enumerate(cs):  # fill enclosed holes (mesh backrest, floor between the base legs)
            if hier[0][k][3] >= 0:
                cv2.drawContours(keep, [cn], -1, 1, -1)
        self.mask = cv2.GaussianBlur(keep.astype(np.float32), (5, 5), 0)
        self.patch = c[y0:y1, x0:x1].astype(np.float32)
        # Contact shadow: darkening of the floor around the base in the chair plate vs the empty plate.
        lum = lambda im: cv2.cvtColor(im.astype(np.uint8), cv2.COLOR_BGR2GRAY).astype(np.float32) + 1  # noqa: E731
        ratio = cv2.GaussianBlur(lum(c[y0:y1, x0:x1]) / lum(self.e[y0:y1, x0:x1]), (0, 0), 6)
        floor = np.zeros_like(ratio)
        floor[330 - y0 :, :] = 1
        self.shadow = 1 - (1 - np.clip(ratio, 0.55, 1)) * floor * (1 - self.mask)
        self.dst = (x0 + CHAIR_DX, y0, x1 + CHAIR_DX, y1)
        ys, xs = np.nonzero(keep)
        tx0 = x0 + CHAIR_DX
        self.hud = (tx0 + xs.min() - 12, y0 + ys.min() - 12, tx0 + xs.max() + 12, y0 + ys.max() + 8)
        self.rob = robot_masks(sh)

    def __call__(self, f, j, t):
        rob = np.unpackbits(self.rob[j])[: H * W].reshape(H, W)
        out = self.decable(f, rob)
        x0, y0, x1, y1 = self.dst
        rf = cv2.GaussianBlur(cv2.dilate(rob, np.ones((3, 3), np.uint8)).astype(np.float32), (5, 5), 0)[y0:y1, x0:x1]
        roi = out[y0:y1, x0:x1].astype(np.float32)
        roi *= (1 - (1 - self.shadow) * (1 - rf))[..., None]
        a = (self.mask * (1 - rf))[..., None]
        out[y0:y1, x0:x1] = np.clip(self.patch * a + roi * (1 - a), 0, 255).astype(np.uint8)
        if t >= HUD_FROM:
            self.draw_hud(out, min(1.0, (t - HUD_FROM) / 0.4))
        return out

    def decable(self, f, rob):
        """Replaces cable on the floor outside the robot matte with the empty plate, gain-matched to the frame."""
        ff = f.astype(np.float32)
        small = lambda im: cv2.medianBlur(cv2.resize(im, (W // 8, H // 8), interpolation=cv2.INTER_AREA), 5)  # noqa: E731
        g = np.clip(small(f).astype(np.float32) / (small(self.e.astype(np.uint8)).astype(np.float32) + 1), 0.8, 1.25)
        fill = self.e * cv2.resize(g, (W, H), interpolation=cv2.INTER_LINEAR)
        dl = cv2.cvtColor(f, cv2.COLOR_BGR2GRAY).astype(np.float32) - cv2.cvtColor(
            np.clip(fill, 0, 255).astype(np.uint8), cv2.COLOR_BGR2GRAY
        )
        bright = (dl > 16).astype(np.uint8)
        dark = (dl < -16).astype(np.uint8)
        blob = cv2.morphologyEx(dark, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (21, 21)))
        cab = cv2.dilate(bright | (dark & (1 - blob)), np.ones((5, 5), np.uint8))
        cab &= 1 - cv2.dilate(blob, np.ones((41, 41), np.uint8))  # keep the robot's shadow untouched
        cab[:FLOOR_Y] = 0
        ys, xs = np.nonzero(rob)
        cab[: ys.max() + 30, max(0, xs.min() - 30) : xs.max() + 30] = 0  # cable hanging from the robot stays whole
        a = cv2.GaussianBlur(cab.astype(np.float32), (7, 7), 0)[..., None]
        return np.clip(ff * (1 - a) + fill * a, 0, 255).astype(np.uint8)

    def draw_hud(self, f, k):
        x0, y0, x1, y1 = self.hud
        ov = f.copy()
        col, L, th = (90, 230, 120), 26, 3
        for px, py, dx, dy in [(x0, y0, 1, 1), (x1, y0, -1, 1), (x0, y1, 1, -1), (x1, y1, -1, -1)]:
            cv2.line(ov, (px, py), (px + dx * L, py), col, th, cv2.LINE_AA)
            cv2.line(ov, (px, py), (px, py + dy * L), col, th, cv2.LINE_AA)
        cv2.rectangle(ov, (x0, y0), (x1, y1), col, 1, cv2.LINE_AA)
        (tw, tht), _ = cv2.getTextSize("chair", cv2.FONT_HERSHEY_SIMPLEX, 0.7, 2)
        cv2.rectangle(ov, (x0, y0 - tht - 12), (x0 + tw + 12, y0), col, -1)
        cv2.putText(ov, "chair", (x0 + 6, y0 - 7), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (20, 30, 20), 2, cv2.LINE_AA)
        cv2.addWeighted(ov, k, f, 1 - k, 0, f)


def render(name):
    sh = SHOTS[name]
    blur, chair = Blur(), (Chair(sh) if sh.get("chair") else None)
    n_out = int(sh["d"] * FPS / sh["sp"])
    enc = subprocess.Popen(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "bgr24",
            "-s",
            f"{W}x{H}",
            "-r",
            str(FPS),
            "-i",
            "-",
            "-vf",
            GRADE,
            "-c:v",
            "libx264",
            "-crf",
            "14",
            "-preset",
            "fast",
            "-pix_fmt",
            "yuv420p",
            str(OUT / f"{name}.mp4"),
        ],
        stdin=subprocess.PIPE,
    )
    i, last, n_keep = 0, None, sh.get("frames", n_out)
    for j, f in enumerate(decode(sh["s"], sh["d"])):
        while i < n_keep and int(i * sh["sp"]) == j:
            g = f
            if chair:
                g = chair(g, j, sh["s"] + j / FPS)
            g = blur(g)
            last = warp(g, *camera(sh["cam"], i / max(1, n_out - 1)))
            enc.stdin.write(last.tobytes())
            i += 1
    for _ in range(int(sh.get("hold", 0) * FPS)):
        enc.stdin.write(last.tobytes())
    enc.stdin.close()
    enc.wait()
    return f"{name} ok ({i} frames)"


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    names = sys.argv[1:] or list(SHOTS)
    with ProcessPoolExecutor(max_workers=min(len(names), 3)) as ex:
        for msg in ex.map(render, names):
            print(msg, flush=True)
