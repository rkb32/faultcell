"""Finds the bracket, measures it and decides pass or fail. Knows only the image, the calibration and the drawing.
Fail-safe rule: anything that cannot be checked is a reject."""
from dataclasses import dataclass, field

import cv2
import numpy as np

from vision.part import GRID, N, decode

MIN_CONTRAST = 25.0         # grey levels between part and background
EDGE_MIN = .40              # edge strength needed, as a share of the part/background contrast
EDGE_TOL = .35              # mm from the drawing before an outline point counts as wrong
EDGE_RUN = 4                # this many wrong points in a row (1 mm apart) = something covers the outline
RAYS_MIN = .75              # share of a hole's edge that must be visible
SCRATCH_Z = 9.0             # line response against the surface's own noise
SCRATCH_CONTRAST = .07      # and at least this much darker or brighter than the metal
MAX_NOISE = 12.0            # grey levels; above this a faint scratch is lost. Normal pictures: 2 to 6
MIN_FOCUS = .62             # edge strength as a share of the contrast. About .77 at 1.5 px blur, .58 at 2.5
PPM = 8                     # pixels per mm in the straightened picture of the part
HX, HY = 34, 24             # mm it covers around the part centre


@dataclass
class Result:
    found: bool = False
    passed: bool = False
    code: int = 0
    x: float = 0.0
    y: float = 0.0
    angle: float = 0.0
    reason: str = "NO_PART"
    detail: dict = field(default_factory=dict)


def picture_noise(img):
    """Grey-level noise, measured from the picture alone. The filter removes flat areas and even slopes."""
    d = cv2.filter2D(img, cv2.CV_32F, np.array([[1, -2, 1], [-2, 4, -2], [1, -2, 1]], np.float32))
    return float(np.median(np.abs(d)) / (.6745 * 6))


def _step_edges(prof, step, sign):
    """Strongest step in each row of `prof`. Returns its position (samples, sub-sample) and height."""
    sig = .3
    t = np.arange(-round(3 * sig / step), round(3 * sig / step) + 1) * step
    k = t / sig ** 2 * np.exp(-t * t / (2 * sig * sig)) * step
    k /= k[t > 0].sum()
    r = sign * cv2.filter2D(prof, cv2.CV_32F, k[None].astype(np.float32), borderType=cv2.BORDER_REPLICATE)
    h = len(t) // 2
    j = np.argmax(r[:, h:-h], 1) + h
    i = np.arange(len(r))
    a, b, c = r[i, j - 1], r[i, j], r[i, j + 1]
    den = a - 2 * b + c
    return j + np.where(den < 0, .5 * (a - c) / np.where(den < 0, den, 1), 0), b


def _longest_run(bad):
    run = best = 0
    for b in bad:
        run = run + 1 if b else 0
        best = max(best, run)
    return best


class Inspector:
    def __init__(self, calibration, spec):
        self.cal, self.spec = calibration, spec
        s = spec
        # low-resolution, straightened view of the work area, used only to find the part
        self.x0, self.y1, self.ppm = -84.0, 64.0, 3.0
        X, Y = np.meshgrid(self.x0 + np.arange(504) / self.ppm, self.y1 - np.arange(384) / self.ppm)
        self.coarse = tuple(a.astype(np.float32) for a in calibration.mm_to_px(X, Y))
        # outline points on the four straight sides, away from corners and notch
        hx, hy = s.length / 2, s.width / 2
        xs, ys = np.arange(-hx + 4, hx - 3.9), np.arange(-hy + 4, hy - 3.9)
        top = xs[np.abs(xs - s.notch[0]) > s.notch[1] / 2 + 1.5]
        sides = [(np.column_stack([xs, 0 * xs - hy]), (0, -1)), (np.column_stack([top, 0 * top + hy]), (0, 1)),
                 (np.column_stack([0 * ys - hx, ys]), (-1, 0)), (np.column_stack([0 * ys + hx, ys]), (1, 0))]
        self.edge_p = np.vstack([p for p, _ in sides])
        self.edge_n = np.vstack([np.tile(np.array(n, float), (len(p), 1)) for p, n in sides])
        self.edge_side = np.concatenate([np.full(len(p), i) for i, (p, _) in enumerate(sides)])
        # corners and notch walls: checked, but not used to find the position
        a = np.radians([15, 45, 75])
        pts = [np.column_stack([i * (hx - s.corner + s.corner * np.cos(a)), j * (hy - s.corner + s.corner * np.sin(a)),
                                i * np.cos(a), j * np.sin(a)]) for i in (-1, 1) for j in (-1, 1)]
        nx, nw, nd = s.notch
        wy, bx = np.arange(hy - nd + 1, hy - .9), np.arange(nx - nw / 2 + 1, nx + nw / 2 - .9)
        pts += [np.column_stack([0 * wy + nx + i * nw / 2, wy, 0 * wy - i, 0 * wy]) for i in (-1, 1)]
        pts += [np.column_stack([bx, 0 * bx + hy - nd, 0 * bx, 0 * bx + 1])]
        self.extra = np.vstack(pts)
        # masks in the part's own frame
        x, y = np.meshgrid(-HX + np.arange(2 * HX * PPM) / PPM, HY - np.arange(2 * HY * PPM) / PPM)
        self.px, self.py = x, y
        inside = lambda m: (np.abs(x) < hx - m) & (np.abs(y) < hy - m)
        notch = lambda m: (np.abs(x - s.notch[0]) < s.notch[1] / 2 + m) & (y > hy - s.notch[2] - m)
        label = (np.abs(x - s.label[0]) < 7.8) & (np.abs(y - s.label[1]) < 7.8)
        surf = inside(1.5) & ~notch(1.5) & ~label
        for a, b, d in s.holes:
            surf &= np.hypot(x - a, y - b) > d / 2 + 1.5
        self.surface = surf
        self.around = ~inside(-1.5) & (np.abs(x) < hx + 3.5) & (np.abs(y) < hy + 3.5)
        self.notch = notch(-1.2) & (y < hy - 1)
        q = 2                               # the scratch search runs at half resolution
        self.small = cv2.erode(surf.astype(np.uint8), np.ones((3, 3)))[::q, ::q].astype(bool)
        self.poly = np.stack([np.ones_like(x), x / 30, y / 20, (x / 30) ** 2, (y / 20) ** 2, x * y / 600], -1)[::q, ::q]
        self.lines = [self._line_kernel(a, PPM / q) for a in np.arange(0, 180, 180 / 18)]
        # code module centres: data, dark border, white margin
        c = (np.arange(GRID) - (GRID - 1) / 2) * s.module
        gx, gy = np.meshgrid(c, -c)
        ring = np.ones((GRID, GRID), bool)
        ring[1:-1, 1:-1] = False
        out = (GRID / 2 * s.module + .6) / (3 * s.module)
        self.mod = np.concatenate([np.column_stack([gx[~ring], gy[~ring]]), np.column_stack([gx[ring], gy[ring]]),
                                   np.column_stack([gx[ring], gy[ring]]) * out])

    @staticmethod
    def _line_kernel(deg, ppm, length=5.0, inner=.2, outer=.6):
        h = int(np.ceil((length / 2 + 1) * ppm))
        x, y = np.meshgrid(np.arange(-h, h + 1) / ppm, -np.arange(-h, h + 1) / ppm)
        a = np.radians(deg)
        t, s = np.cos(a) * x + np.sin(a) * y, -np.sin(a) * x + np.cos(a) * y
        g = lambda sg: np.exp(-s * s / (2 * sg * sg)) / sg
        along = np.clip((length / 2 - np.abs(t)) * ppm + .5, 0, 1)
        k = (g(inner) - g(outer)) * along
        k -= along * k.sum() / along.sum()
        ideal = np.clip((.2 - np.abs(s)) * ppm + .5, 0, 1)      # a 0.4 mm wide line answers with its contrast
        return (k / (k * ideal).sum()).astype(np.float32)

    def _sample(self, img, X, Y):
        u, v = self.cal.mm_to_px(X, Y)
        return cv2.remap(img, u.astype(np.float32), v.astype(np.float32), cv2.INTER_LINEAR, borderValue=0)

    def _world(self, pose, x, y):
        c, s = np.cos(pose[2]), np.sin(pose[2])
        return pose[0] + c * x - s * y, pose[1] + s * x + c * y

    def _coarse_pose(self, img):
        g = cv2.GaussianBlur(cv2.remap(img, *self.coarse, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE), (0, 0), 1.0)
        level, mask = cv2.threshold(np.clip(g, 0, 255).astype(np.uint8), 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        if not mask.any() or mask.all() or g[mask > 0].mean() - g[mask == 0].mean() < MIN_CONTRAST:
            return None
        cs, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        c = max(cs, key=cv2.contourArea)[:, 0].astype(np.float32)
        area = cv2.contourArea(c) / self.ppm ** 2
        if not .5 < area / (self.spec.length * self.spec.width) < 1.7:
            return None
        mm = np.column_stack([self.x0 + c[:, 0] / self.ppm, self.y1 - c[:, 1] / self.ppm]).astype(np.float32)
        box = cv2.boxPoints(cv2.minAreaRect(mm))
        e1, e2 = box[1] - box[0], box[2] - box[1]
        e = e1 if np.hypot(*e1) > np.hypot(*e2) else e2
        cx, cy = box.mean(0)
        best = None
        for th in (np.arctan2(e[1], e[0]), np.arctan2(-e[1], -e[0])):   # the label and the holes tell which way round
            pose = np.array([cx, cy, th], float)
            s, a = self.spec, np.linspace(0, 2 * np.pi, 24, endpoint=False)
            ring = self._sample(img, *self._world(pose, s.label[0] + 6 * np.cos(a), s.label[1] + 6 * np.sin(a))).mean()
            holes = np.mean([self._sample(img, *self._world(pose, hx + d / 4 * np.cos(a), hy + d / 4 * np.sin(a))).mean()
                             for hx, hy, d in s.holes])
            if best is None or ring - holes > best[0]:
                best = ring - holes, pose
        return best[1]

    def _fine_pose(self, img, pose):
        """Least squares on the outline, ignoring points that do not fit."""
        step, reach = .1, 3.0
        t = np.arange(-reach, reach + step / 2, step)
        p, n = self.edge_p, self.edge_n
        A = np.column_stack([n, n[:, 1] * p[:, 0] - n[:, 0] * p[:, 1]])
        contrast = None
        for _ in range(4):
            x, y = p[:, :1] + n[:, :1] * t, p[:, 1:] + n[:, 1:] * t
            prof = self._sample(img, *self._world(pose, x, y))
            if contrast is None:
                contrast = np.median(prof[:, :10].mean(1)) - np.median(prof[:, -10:].mean(1))
                if contrast < MIN_CONTRAST:
                    return pose, None, contrast
            j, amp = _step_edges(prof, step, -1)
            d = t[0] + j * step
            ok = amp > EDGE_MIN * contrast
            if ok.sum() < 20:
                return pose, None, contrast
            w = ok.astype(float)
            for _ in range(12):
                q = np.linalg.lstsq(A * w[:, None], d * w, rcond=None)[0]
                r = d - A @ q
                w = ok * np.clip(1 - (r / .8) ** 2, 0, 1)
                if w.sum() < 10:
                    return pose, None, contrast
            self.focus = float(np.median(amp[ok]) / contrast)
            dx, dy = self._world([0, 0, pose[2]], q[0], q[1])
            pose = np.array([pose[0] + dx, pose[1] + dy, pose[2] + q[2]])
        return pose, ok & (np.abs(r) < EDGE_TOL), contrast

    def _corners_and_notch(self, img, pose, contrast):
        """Wrong points in the worst corner (of 3) and along the notch walls."""
        t = np.arange(-3, 3.05, .1)
        e = self.extra
        j, amp = _step_edges(self._sample(img, *self._world(pose, e[:, :1] + e[:, 2:3] * t, e[:, 1:2] + e[:, 3:] * t)), .1, -1)
        bad = (amp < EDGE_MIN * contrast) | (np.abs(t[0] + j * .1) > EDGE_TOL)
        return int(bad[:12].reshape(4, 3).sum(1).max()), int(bad[12:].sum())

    def _hole(self, img, pose, hx, hy, dia, contrast):
        """Diameter and centre offset, or None when there is no hole."""
        step, n = .08, 72
        a = np.arange(n) * 2 * np.pi / n
        rad = np.arange(.4, dia / 2 + 2.6, step)
        cx = cy = 0.0
        for _ in range(2):
            x, y = hx + cx + np.outer(np.cos(a), rad), hy + cy + np.outer(np.sin(a), rad)
            j, amp = _step_edges(self._sample(img, *self._world(pose, x, y)), step, 1)
            ok = amp > EDGE_MIN * contrast
            if ok.mean() < RAYS_MIN:
                return None
            r = rad[0] + j * step
            w = ok.astype(float)
            A = np.column_stack([np.ones(n), np.cos(a), np.sin(a)])
            for _ in range(8):
                q = np.linalg.lstsq(A * w[:, None], r * w, rcond=None)[0]
                w = ok * np.clip(1 - ((r - A @ q) / .4) ** 2, 0, 1)
                if w.sum() < n / 2:
                    return None
            cx, cy = cx + q[1], cy + q[2]
        return 2 * q[0], np.hypot(cx, cy)

    def _scratch(self, flat, metal):
        g = cv2.resize(flat, None, fx=.5, fy=.5, interpolation=cv2.INTER_AREA)
        m = self.small
        P, v = self.poly[m], g[m]
        keep = np.ones(len(v), bool)
        for _ in range(3):                  # remove the lighting, ignoring marks
            q = np.linalg.lstsq(P[keep], v[keep], rcond=None)[0]
            r = v - P @ q
            keep = np.abs(r) < 3 * 1.4826 * np.median(np.abs(r)) + 1e-6
        res = np.zeros(g.shape, np.float32)
        res[m] = r / metal
        z = c = 0.0
        for k in self.lines:
            a = np.abs(cv2.filter2D(res, cv2.CV_32F, k, borderType=cv2.BORDER_CONSTANT))[m]
            i = a.argmax()
            zi = a[i] / (1.4826 * np.median(a) + 1e-9)
            if a[i] > SCRATCH_CONTRAST and zi > z:
                z, c = float(zi), float(a[i])
        return z, c

    def _read_code(self, flat):
        s = self.spec
        soft = cv2.blur(flat, (5, 5))
        nd, nb = N * N, 4 * (GRID - 1)

        def look(dx, dy, a):
            c, sn = np.cos(a)[:, None], np.sin(a)[:, None]
            x = s.label[0] + dx[:, None] + c * self.mod[:, 0] - sn * self.mod[:, 1]
            y = s.label[1] + dy[:, None] + sn * self.mod[:, 0] + c * self.mod[:, 1]
            return cv2.remap(soft, ((x + HX) * PPM).astype(np.float32), ((HY - y) * PPM).astype(np.float32), cv2.INTER_LINEAR)

        best = np.zeros(3)
        for span, step, rot in ((.6, .15, 2.0), (.12, .04, .75)):   # labels are never placed perfectly
            d = np.arange(-span, span + step / 2, step)
            g = np.stack(np.meshgrid(d, d, np.radians([-rot, -rot / 2, 0, rot / 2, rot])), -1).reshape(-1, 3) + best
            v = look(*g.T)
            best = g[np.argmax(v[:, nd + nb:].mean(1) - v[:, nd:nd + nb].mean(1))]
        v = look(*best[:, None])[0]
        dark, white = v[nd:nd + nb], v[nd + nb:]
        lo, hi = np.median(dark), np.median(white)
        if hi - lo < MIN_CONTRAST:
            return 0
        mid = (lo + hi) / 2
        if (dark > mid).any() or (white < mid).any():
            return 0
        return decode((v[:nd] < mid).reshape(N, N))

    def inspect(self, image):
        img = np.asarray(image, np.float32)
        noise = picture_noise(img)
        if noise > MAX_NOISE:               # a picture that cannot be judged is never a pass
            return Result(reason="BAD_PICTURE", detail={"all": ["BAD_PICTURE"], "noise": round(noise, 1)})
        self.focus = None
        pose = self._coarse_pose(img)
        if pose is None:
            return Result()
        pose, good, contrast = self._fine_pose(img, pose)
        ang = float((np.degrees(pose[2]) + 180) % 360 - 180)
        if good is not None and self.focus < MIN_FOCUS:
            return Result(True, False, 0, float(pose[0]), float(pose[1]), ang, "BAD_PICTURE",
                          {"all": ["BAD_PICTURE"], "noise": round(noise, 1), "focus": round(self.focus, 2)})
        res = Result(True, False, 0, float(pose[0]), float(pose[1]), ang, "OCCLUDED")
        why = []
        if good is None:
            res.detail = {"all": ["OCCLUDED"]}
            return res
        run = max(_longest_run(~good[self.edge_side == i]) for i in range(4))
        corner, walls = self._corners_and_notch(img, pose, contrast)
        if run >= EDGE_RUN or good.mean() < .9 or corner >= 2:
            why.append("OCCLUDED")
        flat = self._sample(img, *self._world(pose, self.px, self.py))
        metal, back = np.median(flat[self.surface]), np.median(flat[self.around])
        if (flat[self.notch].mean() - back) / max(metal - back, 1) > .5:
            why.append("MISSING_NOTCH")
        elif walls >= EDGE_RUN and "OCCLUDED" not in why:
            why.append("OCCLUDED")
        holes = []
        for hx, hy, dia in self.spec.holes:
            h = self._hole(img, pose, hx, hy, dia, contrast)
            holes.append(None if h is None else round(float(h[0]), 3))
            if h is None:
                why.append("MISSING_HOLE")
            elif abs(h[0] - dia) > self.spec.hole_tol:
                why.append("HOLE_SIZE")
            elif h[1] > self.spec.hole_pos_tol:
                why.append("HOLE_POSITION")
        z, c = self._scratch(flat, metal)
        if z > SCRATCH_Z:
            why.append("SCRATCH")
        res.code = int(self._read_code(flat))
        if res.code == 0:
            why.append("NO_READ")
        res.passed, res.reason = not why, why[0] if why else "OK"
        res.detail = {"all": why, "holes": holes, "scratch_z": round(z, 1), "scratch_contrast": round(c, 3),
                      "outline": round(float(good.mean()), 3), "outline_run": run, "corner": corner, "notch_walls": walls, "contrast": round(float(contrast), 1),
                      "noise": round(noise, 1), "focus": round(self.focus, 2)}
        return res
