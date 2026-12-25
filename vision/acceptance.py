"""Factory acceptance test for the camera. The limits are in limits.py and were written before the first run.

python -m vision.acceptance tune     seeds that may be used while changing the inspector
python -m vision.acceptance final    seeds kept for the final measurement, with a different camera mounting
python -m vision.acceptance sweep    noise and blur raised step by step until the limits are missed"""
import json
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import cv2
import numpy as np

from vision import limits as L
from vision import scene
from vision.calibrate import calibrate
from vision.inspector import Inspector
from vision.part import JOBS

SPLITS = {"tune": (101, 1_000_000), "final": (202, 9_000_000), "sweep": (303, 5_000_000), "final2": (404, 13_000_000)}    # camera, first seed
BAD = [k for k in scene.KINDS if k not in ("good", "empty")]
REASON = {"good": "OK", "missing_hole": "MISSING_HOLE", "hole_size": "HOLE_SIZE", "wrong_part": "HOLE_SIZE",
          "missing_notch": "MISSING_NOTCH", "scratch": "SCRATCH", "occluded": "OCCLUDED", "code_damaged": "NO_READ",
          "empty": "NO_PART"}
_state = {}


def station(camera_seed):
    if camera_seed not in _state:
        cv2.setNumThreads(1)
        cam = scene.TrueCamera(camera_seed)
        cal = calibrate(scene.render_target(cam, camera_seed))
        _state[camera_seed] = cam, cal, Inspector(cal, JOBS[1])
    return _state[camera_seed]


def one(job):
    camera_seed, kind, seed, extra = job
    cam, _, ins = station(camera_seed)
    img, truth = scene.render(cam, kind, seed, **extra)
    return ins.inspect(img), truth


def calibration_error(camera_seed):
    """Worst error over the area where a part can lie, against the true camera."""
    cam, cal, _ = station(camera_seed)
    X, Y = np.meshgrid(np.linspace(-74, 74, 60), np.linspace(-54, 54, 45))
    a, b = cal.px_to_mm(*cam.world_to_px(X, Y))
    return float(np.hypot(a - X, b - Y).max())


def judge(pairs, repeats=(), calibration=None):
    """Turns results and truths into numbers and one PASS/FAIL per limit. No evidence for a limit = FAIL."""
    good = [p for p in pairs if p[1].good]
    bad = [p for p in pairs if not p[1].good]
    seen = [p for p in pairs if p[1].kind not in ("empty", "occluded")]
    m = {"good parts": len(good), "bad parts": len(bad),
         "false accepts": sum(r.passed for r, _ in bad), "false rejects": sum(not r.passed for r, _ in good),
         "wrong codes": sum(r.code not in (0, t.code) for r, t in pairs),
         "position max mm": max((np.hypot(r.x - t.x, r.y - t.y) if r.found else 999. for r, t in seen), default=999.),
         "angle max deg": max((abs((r.angle - t.angle + 180) % 360 - 180) if r.found else 999. for r, t in seen), default=999.)}
    he = [abs(h - d) for r, t in seen for h, d in zip(r.detail.get("holes", []), t.holes) if h and d]
    m["hole max mm"] = max(he, default=999.)
    m["right reason rate"] = sum(r.reason == REASON[t.kind] for r, t in bad) / max(len(bad), 1)
    ok = {"false accepts": bool(bad) and m["false accepts"] <= L.FALSE_ACCEPTS_MAX,
          "false rejects": bool(good) and m["false rejects"] <= L.FALSE_REJECT_RATE_MAX * len(good),
          "wrong codes": bool(good) and m["wrong codes"] <= L.WRONG_CODES_MAX,
          "position": m["position max mm"] <= L.POSITION_MAX_MM, "angle": m["angle max deg"] <= L.ANGLE_MAX_DEG,
          "hole size": m["hole max mm"] <= L.HOLE_MAX_MM, "reason": m["right reason rate"] >= L.REASON_RATE_MIN}
    if repeats:
        r = [p[0] for p in repeats]
        m["repeat shots"], m["repeat verdicts"] = len(r), sorted({x.reason for x in r})
        m["repeat 3s mm"] = 3 * float(max(np.std([x.x for x in r], ddof=1), np.std([x.y for x in r], ddof=1)))
        m["repeat 3s deg"] = 3 * float(np.std([x.angle for x in r], ddof=1))
        ok["repeat"] = (m["repeat verdicts"] == ["OK"] and m["repeat 3s mm"] <= L.REPEAT_POSITION_3S_MM
                        and m["repeat 3s deg"] <= L.REPEAT_ANGLE_3S_DEG)
    if calibration is not None:
        m["calibration max mm"], ok["calibration"] = calibration, calibration <= L.CALIBRATION_MAX_MM
    m = {k: round(float(v), 4) if isinstance(v, (float, np.floating)) else v for k, v in m.items()}
    return m, {k: bool(v) for k, v in ok.items()}


def main(split):
    cam, base = SPLITS[split]
    out, t0 = Path(__file__).parent / "results", time.time()
    out.mkdir(exist_ok=True)
    with ProcessPoolExecutor(6) as pool:
        if split == "sweep":
            jobs, levels = [], [("noise", v) for v in (10, 20, 30, 40, 60)] + [("blur", v) for v in (2, 2.5, 3, 4, 5)]
            for name, v in levels:
                kinds = ["good"] * 16 + BAD * 3
                jobs += [(cam, k, base + i, {name: v}) for i, k in enumerate(kinds)]
            res, n, table = list(pool.map(one, jobs, chunksize=8)), len(jobs) // len(levels), []
            for i, (name, v) in enumerate(levels):
                m, ok = judge(res[i * n:i * n + n])
                table.append({name: v, "failed": [k for k, o in ok.items() if not o], **m})
                print(f"{name:5s} {v:4} {'PASS' if all(ok.values()) else 'FAIL ' + ', '.join(table[-1]['failed']):60s} "
                      f"false accepts {m['false accepts']}/{m['bad parts']} false rejects {m['false rejects']}/{m['good parts']}")
            report = {"parts per level": n, "levels": table}
        else:
            kinds = ["good"] * 150 + BAD * 30 + ["empty"] * 10
            jobs = [(cam, k, base + i, {}) for i, k in enumerate(kinds)]
            again = [(cam, "good", base, {"shot": s + 1}) for s in range(30)]
            res = list(pool.map(one, jobs + again, chunksize=8))
            pairs, repeats = res[:len(jobs)], res[len(jobs):]
            m, ok = judge(pairs, repeats, calibration_error(cam))
            table = {k: {} for k in scene.KINDS}
            for r, t in pairs:
                table[t.kind][r.reason] = table[t.kind].get(r.reason, 0) + 1
            for k, v in m.items():
                print(f"{k:20s} {v}")
            for k, v in table.items():
                print(f"  {k:14s} {v}")
            for r, t in pairs:
                if r.passed != t.good or r.reason != REASON[t.kind]:
                    print("  MISS", t.kind, t.detail, r.reason, r.detail)
            print({k: "PASS" if v else "FAIL" for k, v in ok.items()})
            print("ACCEPTED" if all(ok.values()) else "REJECTED")
            report = {"split": split, "accepted": all(ok.values()), "checks": ok, "measured": m, "answers": table}
    (out / f"{split}.json").write_text(json.dumps(report, indent=1))
    print(f"{time.time() - t0:.0f} s")
    return report


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "tune")
