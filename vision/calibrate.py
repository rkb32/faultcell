"""Pixel-to-mm calibration from one picture of a dot plate whose dot positions are known. It sees only the image."""
import json
from dataclasses import dataclass

import cv2
import numpy as np
from scipy.optimize import least_squares

PITCH, COLS, ROWS = 12.0, 6, 4      # the plate drawing: big dot at the origin, medium dot two pitches along +X


class CalibrationError(Exception):
    pass


@dataclass
class Calibration:
    """mm = H * (q * (1 + a r^2 + b r^4)), q = pixel offset from the image centre divided by `scale`."""
    H: np.ndarray
    a: float
    b: float
    centre: tuple
    scale: float
    rms_mm: float = 0.0
    worst_mm: float = 0.0
    dots: int = 0

    def px_to_mm(self, u, v):
        x, y = (u - self.centre[0]) / self.scale, (v - self.centre[1]) / self.scale
        r2 = x * x + y * y
        d = 1 + self.a * r2 + self.b * r2 * r2
        return _apply(self.H, x * d, y * d)

    def mm_to_px(self, X, Y):
        xu, yu = _apply(np.linalg.inv(self.H), X, Y)
        x, y = xu, yu
        for _ in range(8):
            r2 = x * x + y * y
            d = 1 + self.a * r2 + self.b * r2 * r2
            x, y = xu / d, yu / d
        return x * self.scale + self.centre[0], y * self.scale + self.centre[1]

    def save(self, path):
        with open(path, "w") as f:
            json.dump({**self.__dict__, "H": self.H.tolist()}, f, indent=1)

    @staticmethod
    def load(path):
        with open(path) as f:
            d = json.load(f)
        return Calibration(**{**d, "H": np.array(d["H"]), "centre": tuple(d["centre"])})


def _apply(H, x, y):
    w = H[2, 0] * x + H[2, 1] * y + H[2, 2]
    return (H[0, 0] * x + H[0, 1] * y + H[0, 2]) / w, (H[1, 0] * x + H[1, 1] * y + H[1, 2]) / w


def find_dots(img):
    """Centres (sub-pixel) and areas of round dark dots that are completely in the picture."""
    g = cv2.GaussianBlur(img, (0, 0), 1.2)
    white = cv2.GaussianBlur(cv2.dilate(g, np.ones((61, 61))), (0, 0), 20).astype(np.float32)
    dark = np.clip(1 - g / white, 0, 1)
    _, lab, st, _ = cv2.connectedComponentsWithStats((dark > .4).astype(np.uint8))
    out = []
    for i in range(1, len(st)):
        x, y, w, h, area = st[i]
        if area < 200 or not .8 < w / h < 1.25 or not .7 < area / (w * h) < .86:
            continue
        x0, y0, x1, y1 = x - 4, y - 4, x + w + 4, y + h + 4
        if x0 < 0 or y0 < 0 or x1 > img.shape[1] or y1 > img.shape[0]:
            continue
        wgt = np.clip(dark[y0:y1, x0:x1] - .08, 0, None)
        s = wgt.sum()
        out.append((x0 + (wgt.sum(0) * np.arange(w + 8)).sum() / s, y0 + (wgt.sum(1) * np.arange(h + 8)).sum() / s, area))
    return np.array(out).reshape(-1, 3)


def calibrate(img, max_rms_mm=.05):
    dots = find_dots(img)
    expected = (2 * COLS + 1) * (2 * ROWS + 1)
    if len(dots) < .8 * expected:
        raise CalibrationError(f"found {len(dots)} of {expected} dots")
    order = np.argsort(-dots[:, 2])
    o, m = dots[order[0], :2], dots[order[1], :2]
    if dots[order[0], 2] < 1.25 * dots[order[1], 2] or dots[order[1], 2] < 1.25 * dots[order[2], 2]:
        raise CalibrationError("origin and direction dots not found")
    ex = (m - o) / (2 * PITCH)              # pixels per mm along +X
    ey = np.array([ex[1], -ex[0]])          # +Y points up in the picture, not mirrored
    p = dots[:, :2]
    H = np.linalg.inv(np.array([[ex[0], ey[0], o[0]], [ex[1], ey[1], o[1]], [0, 0, 1]]))
    for _ in range(3):                      # number the dots, refit, number again
        X, Y = _apply(H, p[:, 0], p[:, 1])
        i, j = np.rint(X / PITCH), np.rint(Y / PITCH)
        ok = ((np.abs(i) <= COLS) & (np.abs(j) <= ROWS) & (np.abs(X - i * PITCH) < 4) & (np.abs(Y - j * PITCH) < 4))
        if ok.sum() < .8 * expected:
            raise CalibrationError(f"only {ok.sum()} dots fit the plate drawing")
        H, _ = cv2.findHomography(p[ok], np.column_stack([i, j])[ok] * PITCH)
    if len(set(zip(i[ok], j[ok]))) != ok.sum():
        raise CalibrationError("two dots were given the same number")
    p, X, Y = p[ok], i[ok] * PITCH, j[ok] * PITCH
    h, w = img.shape
    centre, scale = ((w - 1) / 2, (h - 1) / 2), np.hypot(w, h) / 2
    S = np.array([[scale, 0, centre[0]], [0, scale, centre[1]], [0, 0, 1]])
    H0 = H @ S

    def make(q):
        return Calibration(np.append(q[:8], 1).reshape(3, 3), q[8], q[9], centre, scale)

    def err(q):
        x, y = make(q).px_to_mm(p[:, 0], p[:, 1])
        return np.concatenate([x - X, y - Y])

    fit = least_squares(err, np.append((H0 / H0[2, 2]).ravel()[:8], [0, 0]), x_scale="jac", loss="soft_l1", f_scale=.05)
    cal = make(fit.x)
    d = np.hypot(*err(fit.x).reshape(2, -1))
    cal.rms_mm, cal.worst_mm, cal.dots = float(np.sqrt((d ** 2).mean())), float(d.max()), len(d)
    if cal.rms_mm > max_rms_mm:
        raise CalibrationError(f"dots do not fit: rms {cal.rms_mm:.3f} mm")
    return cal
