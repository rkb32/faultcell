"""Synthetic camera images with known truth. Everything is seeded. The inspector must not import this file."""
from dataclasses import dataclass, field

import cv2
import numpy as np

from vision.part import GRID, JOBS, encode

W, H = 960, 720
PITCH, COLS, ROWS = 12.0, 6, 4      # calibration plate: dots at -6..6 by -4..4 pitches
KINDS = ("good", "missing_hole", "hole_size", "missing_notch", "scratch", "occluded", "code_damaged",
         "wrong_part", "empty")


class TrueCamera:
    """A tilted camera with lens distortion. Its numbers are the truth that calibration has to find on its own."""

    def __init__(self, seed):
        r = np.random.default_rng([seed, 77])
        self.f = 2400 * (1 + r.uniform(-.02, .02))
        self.cx, self.cy = W / 2 + r.uniform(-8, 8), H / 2 + r.uniform(-8, 8)
        self.k1, self.k2 = r.uniform(-.18, -.08), r.uniform(0, .3)
        ax, ay, az = np.radians(r.uniform(-2, 2, 3))
        cx, sx, cy, sy, cz, sz = np.cos(ax), np.sin(ax), np.cos(ay), np.sin(ay), np.cos(az), np.sin(az)
        rot = (np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]]) @ np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
               @ np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]]) @ np.diag([1, -1, -1]))
        self.plane = np.column_stack([rot[:, 0], rot[:, 1], [*r.uniform(-2, 2, 2), 400 + r.uniform(-10, 10)]])
        u, v = np.meshgrid(np.arange(W, dtype=float), np.arange(H, dtype=float))
        self.X, self.Y = (a.astype(np.float32) for a in self.px_to_world(u, v))

    def world_to_px(self, X, Y):
        a = self.plane
        w = a[2, 0] * X + a[2, 1] * Y + a[2, 2]
        x, y = (a[0, 0] * X + a[0, 1] * Y + a[0, 2]) / w, (a[1, 0] * X + a[1, 1] * Y + a[1, 2]) / w
        r2 = x * x + y * y
        d = 1 + self.k1 * r2 + self.k2 * r2 * r2
        return self.f * x * d + self.cx, self.f * y * d + self.cy

    def px_to_world(self, u, v):
        xd, yd = (u - self.cx) / self.f, (v - self.cy) / self.f
        x, y = xd, yd
        for _ in range(12):
            r2 = x * x + y * y
            d = 1 + self.k1 * r2 + self.k2 * r2 * r2
            x, y = xd / d, yd / d
        a = np.linalg.inv(self.plane)
        w = a[2, 0] * x + a[2, 1] * y + a[2, 2]
        return (a[0, 0] * x + a[0, 1] * y + a[0, 2]) / w, (a[1, 0] * x + a[1, 1] * y + a[1, 2]) / w


@dataclass
class Truth:
    kind: str
    good: bool
    x: float = 0.0
    y: float = 0.0
    angle: float = 0.0
    code: int = 0
    holes: list = field(default_factory=list)   # true diameters, None = missing
    detail: str = ""


def _box(x, y, hx, hy, r=0.0):
    qx, qy = np.abs(x) - hx + r, np.abs(y) - hy + r
    return np.hypot(np.maximum(qx, 0), np.maximum(qy, 0)) + np.minimum(np.maximum(qx, qy), 0) - r


def _segment(x, y, p, q):
    dx, dy = q[0] - p[0], q[1] - p[1]
    t = np.clip(((x - p[0]) * dx + (y - p[1]) * dy) / (dx * dx + dy * dy), 0, 1)
    return np.hypot(x - p[0] - t * dx, y - p[1] - t * dy)


def _cover(sdf):
    return np.clip(.5 - sdf * 6.0, 0, 1)    # about 6 pixels per mm


def _finish(img, cam, r, noise, blur, light):
    """Uneven light, vignetting, blur and noise, in the order a camera adds them."""
    a = r.uniform(0, 2 * np.pi)
    X, Y = cam.X / 80, cam.Y / 60
    img = img * (1 + light * (np.cos(a) * X + np.sin(a) * Y) * .75) * (1 - .06 * (X * X + Y * Y))
    if blur > 0:
        img = cv2.GaussianBlur(img, (0, 0), blur)
    img = img + r.standard_normal(img.shape, np.float32) * noise
    return np.clip(np.rint(img), 0, 255).astype(np.uint8)


def render_target(cam, seed, noise=4.0, blur=1.0, light=.15):
    """Calibration plate on its dowel pins. The big dot is the origin, the medium one shows +X."""
    i, j = np.rint(cam.X / PITCH), np.rint(cam.Y / PITCH)
    rad = np.where((i == 0) & (j == 0), 4.0, np.where((i == 2) & (j == 0), 3.25, 2.5))
    d = np.hypot(cam.X - i * PITCH, cam.Y - j * PITCH) - rad
    d = np.where((np.abs(i) <= COLS) & (np.abs(j) <= ROWS), d, 9.0)
    return _finish((210 - 170 * _cover(d)).astype(np.float32), cam, np.random.default_rng([seed, 5]), noise, blur, light)


def _scratch(r, spec):
    """A random scratch with at least 9 mm of it on bare metal."""
    while True:
        c = r.uniform([-26, -16], [26, 16])
        a, ln = r.uniform(0, np.pi), r.uniform(12, 25)
        d = np.array([np.cos(a), np.sin(a)]) * ln / 2
        t = np.linspace(-1, 1, 101)[:, None] * d + c
        x, y = t[:, 0], t[:, 1]
        free = _box(x, y, spec.length / 2 - 2, spec.width / 2 - 2) < 0
        for hx, hy, dia in spec.holes:
            free &= np.hypot(x - hx, y - hy) > dia / 2 + 2
        free &= _box(x - spec.label[0], y - spec.label[1], 8.2, 8.2) > 0
        free &= _box(x - spec.notch[0], y - spec.width / 2, spec.notch[1] / 2 + 2, spec.notch[2] + 2) > 0
        run = best = 0
        for f in free:
            run = run + 1 if f else 0
            best = max(best, run)
        if best * ln / 100 >= 9:
            return c - d, c + d


def render(cam, kind, seed, job=1, noise=None, blur=None, light=None, shot=0, pose=None):
    """One image and its truth. `shot` changes only the camera noise, for repeatability runs."""
    if kind not in KINDS:
        raise ValueError(f"unknown part kind {kind!r}")
    r = np.random.default_rng([seed, KINDS.index(kind), job])
    noise = r.uniform(2, 6) if noise is None else noise
    blur = r.uniform(.7, 1.5) if blur is None else blur
    light = r.uniform(0, .2) if light is None else light
    spec = JOBS[2 if job == 1 else 1] if kind == "wrong_part" else JOBS[job]
    img = np.full((H, W), 50.0, np.float32)
    img += cv2.resize(r.normal(0, 3, (45, 60)).astype(np.float32), (W, H), interpolation=cv2.INTER_CUBIC)
    light_rng = np.random.default_rng([seed, 9, shot]) if shot else r
    if kind == "empty":
        return _finish(img, cam, light_rng, noise, blur, light), Truth(kind, False)

    x0, y0, ang = pose if pose else (r.uniform(-38, 38), r.uniform(-18, 18), r.uniform(-180, 180))
    t = Truth(kind, kind == "good", x0, y0, ang, int(r.integers(1, 1024)))
    dias = [d + r.uniform(-.15, .15) for *_, d in spec.holes]
    centres = [(hx + r.uniform(-.1, .1), hy + r.uniform(-.1, .1)) for hx, hy, _ in spec.holes]
    pick = int(r.integers(len(dias)))
    if kind == "missing_hole":
        dias[pick] = None
    if kind == "hole_size":
        dias[pick] = spec.holes[pick][2] + r.choice([-1, 1]) * r.uniform(.6, 1.2)
        t.detail = f"hole {pick + 1} is {dias[pick]:.2f} mm"
    t.holes = dias

    u, v = cam.world_to_px(x0 + np.array([-42, 42, 42, -42.]), y0 + np.array([-42, -42, 42, 42.]))
    win = np.s_[max(0, int(v.min())):min(H, int(v.max()) + 2), max(0, int(u.min())):min(W, int(u.max()) + 2)]
    c, s = np.cos(np.radians(ang)), np.sin(np.radians(ang))
    dx, dy = cam.X[win] - x0, cam.Y[win] - y0
    x, y = (c * dx + s * dy).astype(np.float32), (-s * dx + c * dy).astype(np.float32)

    size = r.uniform(-.1, .1, 2)
    body = _box(x, y, (spec.length + size[0]) / 2, (spec.width + size[1]) / 2, spec.corner)
    for (hx, hy), dia in zip(centres, dias):
        if dia:
            body = np.maximum(body, dia / 2 - np.hypot(x - hx, y - hy))
    if kind != "missing_notch":
        nx, nw, nd = spec.notch
        body = np.maximum(body, -_box(x - nx, y - spec.width / 2, nw / 2, nd))
    brushed = cv2.GaussianBlur(r.normal(0, 1, (400, 60)).astype(np.float32), (0, 0), sigmaX=6, sigmaY=.8)
    brushed *= 2.5 / brushed.std()
    metal = 165 + cv2.remap(brushed, (x + 30).astype(np.float32), ((y + 20) * 10).astype(np.float32), cv2.INTER_LINEAR,
                            borderMode=cv2.BORDER_REPLICATE)
    if kind == "scratch":
        p, q = _scratch(r, spec)
        depth = r.choice([-1, 1], p=[.7, .3]) * r.uniform(35, 60)
        metal = metal + depth * _cover(_segment(x, y, p, q) - r.uniform(.15, .3))
        t.detail = f"{np.hypot(*(q - p)):.0f} mm scratch"

    # printed label: slightly misplaced, as labels are
    la = np.radians(r.uniform(-1.5, 1.5))
    lx, ly = x - spec.label[0] - r.uniform(-.3, .3), y - spec.label[1] - r.uniform(-.3, .3)
    lx, ly = np.cos(la) * lx + np.sin(la) * ly, -np.sin(la) * lx + np.cos(la) * ly
    k = 24
    grid = np.ones((GRID, GRID), bool)
    grid[1:-1, 1:-1] = encode(t.code)
    tex = np.where(np.kron(np.pad(grid, 1), np.ones((k, k))), 35, 225).astype(np.float32)
    tex = cv2.GaussianBlur(tex, (0, 0), 1.5)
    scale = k / spec.module
    print_ = cv2.remap(tex, (lx * scale + tex.shape[1] / 2 - .5).astype(np.float32),
                       (-ly * scale + tex.shape[0] / 2 - .5).astype(np.float32), cv2.INTER_LINEAR, borderValue=225)
    if kind == "code_damaged":
        bx, by, br = *r.uniform(-2.2, 2.2, 2), r.uniform(2.6, 4)
        print_ = print_ + (r.choice([45., 120., 215.]) - print_) * _cover(np.hypot(lx - bx, ly - by) - br)
    on = _cover(_box(lx, ly, spec.label_size / 2, spec.label_size / 2))
    metal = metal + (print_ - metal) * on

    part = img[win]
    part = part + (metal - part) * _cover(body)
    if kind == "occluded":      # a gripper finger or cable lying over the edge of the part
        side = int(r.integers(4))
        along = r.uniform(-.7, .7)
        hx, hy = spec.length / 2, spec.width / 2
        ex, ey, out = [(hx, along * hy, 0), (along * hx, hy, np.pi / 2), (-hx, along * hy, np.pi),
                       (along * hx, -hy, -np.pi / 2)][side]
        out += r.uniform(-.5, .5)
        depth, half = r.uniform(5, 12), r.uniform(3, 6)
        ox, oy = x - ex, y - ey
        ax, ay = np.cos(out) * ox + np.sin(out) * oy, -np.sin(out) * ox + np.cos(out) * oy
        part = part + (r.uniform(70, 200) - part) * _cover(_box(ax - (30 - depth) / 2, ay, (30 + depth) / 2, half, 1))
        t.detail = f"{2 * half:.0f} mm wide object, {depth:.0f} mm over the edge"
    img[win] = part
    if kind == "code_damaged":
        t.code = 0
    return _finish(img, cam, light_rng, noise, blur, light), t
