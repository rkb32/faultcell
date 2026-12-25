"""Saves three annotated pictures: a good part, a reject and a no-read. Overlays use the measured result only."""
from pathlib import Path

import cv2
import numpy as np

from vision import scene
from vision.acceptance import station


def draw(img, res, ins):
    out = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    s, col = ins.spec, (80, 220, 80) if res.passed else (60, 60, 255)
    a = np.radians(res.angle)
    px = lambda p: np.column_stack(ins.cal.mm_to_px(res.x + np.cos(a) * p[:, 0] - np.sin(a) * p[:, 1],
                                                    res.y + np.sin(a) * p[:, 0] + np.cos(a) * p[:, 1]))
    line = lambda p, c, closed=True: cv2.polylines(out, [np.rint(px(np.array(p, float)) * 16).astype(int)], closed, c, 2,
                                                   cv2.LINE_AA, 4)
    hx, hy, (nx, nw, nd) = s.length / 2, s.width / 2, s.notch
    line([(-hx, -hy), (hx, -hy), (hx, hy), (nx + nw / 2, hy), (nx + nw / 2, hy - nd), (nx - nw / 2, hy - nd),
          (nx - nw / 2, hy), (-hx, hy)], col)
    t = np.linspace(0, 2 * np.pi, 40, endpoint=False)
    for (x, y, d), got in zip(s.holes, res.detail["holes"]):
        r = (got or d) / 2
        line(np.column_stack([x + r * np.cos(t), y + r * np.sin(t)]), (80, 220, 80) if got and abs(got - d) <= s.hole_tol else (60, 60, 255))
        u, v = px(np.array([[x, y]]))[0]
        cv2.putText(out, f"{got:.2f}" if got else "none", (int(u) + 28, int(v) + 5), 0, .5, (0, 230, 255), 1, cv2.LINE_AA)
    l, h = s.label, s.label_size / 2
    line([(l[0] - h, -h), (l[0] + h, -h), (l[0] + h, h), (l[0] - h, h)], (80, 220, 80) if res.code else (60, 60, 255))
    line([(0, 0), (12, 0)], (255, 160, 60), False)
    line([(0, 0), (0, 12)], (60, 220, 220), False)
    for i, text in enumerate((f"{'PASS' if res.passed else 'FAIL'}  {res.reason}", f"code {res.code}",
                              f"x {res.x:.2f}  y {res.y:.2f} mm  angle {res.angle:.2f}")):
        cv2.putText(out, text, (20, 40 + 32 * i), 0, .8, col if i == 0 else (230, 230, 230), 2, cv2.LINE_AA)
    return out


if __name__ == "__main__":
    folder = Path(__file__).parent / "samples"
    folder.mkdir(exist_ok=True)
    cam, _, ins = station(101)
    for name, kind, seed in (("good", "good", 1000003), ("reject", "scratch", 1000005), ("no_read", "code_damaged", 1000004)):
        img, truth = scene.render(cam, kind, seed)
        res = ins.inspect(img)
        cv2.imwrite(str(folder / f"{name}.png"), draw(img, res, ins))
        print(name, res.reason, "code", res.code, "true", truth.code, round(res.x - truth.x, 3), round(res.y - truth.y, 3))
