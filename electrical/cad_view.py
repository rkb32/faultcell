"""Draws the CAD model (out/cad_view.json, written by cad.py) to out/cad_panel.png and out/cad_cell.png"""
import json
from pathlib import Path
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from mpl_toolkits.mplot3d.art3d import Poly3DCollection
OUT = Path(__file__).parent / "out"


def layer(n):
    """Back to front, so the backplate never hides the parts mounted on it"""
    return 0 if n in ("Enclosure", "Backplate") else 1 if n.startswith("Rail_") else 2 if n.startswith("Duct") else 3


for name, (el, az) in {"panel": (18, -62), "cell": (32, -58)}.items():
    parts = json.loads((OUT / "cad_view.json").read_text())[name]
    e, a = np.radians((el, az)); eye = np.array([np.cos(e) * np.cos(a), np.cos(e) * np.sin(a), np.sin(e)])      # far parts first
    f = plt.figure(figsize=(11, 9)); ax = f.add_subplot(projection="3d", computed_zorder=False); pts = []
    for i, q in enumerate(sorted(parts, key=lambda q: (q["alpha"] < 1, layer(q["name"]), np.mean(q["mesh"][0], axis=0) @ eye))):
        v, t = np.array(q["mesh"][0]), np.array(q["mesh"][1]); pts.append(v)
        n = np.cross(v[t[:, 1]] - v[t[:, 0]], v[t[:, 2]] - v[t[:, 0]]); n = n / (np.linalg.norm(n, axis=1, keepdims=True) + 1e-9)
        shade = 0.65 + 0.35 * np.abs(n @ np.array([0.4, 0.55, 0.73])); col = np.clip(np.array(q["color"]) * shade[:, None], 0, 1)
        ax.add_collection3d(Poly3DCollection(v[t], facecolors=np.c_[col, np.full(len(col), q["alpha"])], edgecolors="none", zorder=1 if q["alpha"] == 1 else 2))
    a = np.vstack(pts); lo, hi = a.min(0), a.max(0); ax.set(xlim=(lo[0], hi[0]), ylim=(lo[1], hi[1]), zlim=(lo[2], hi[2])); ax.set_box_aspect(hi - lo)
    ax.view_init(el, az); ax.set_axis_off(); f.savefig(OUT / f"cad_{name}.png", dpi=90, bbox_inches="tight"); plt.close(f)
