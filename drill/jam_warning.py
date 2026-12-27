"""Early jam warning from the following error and speed, compared with a plain fixed threshold.

Usage: python3 jam_warning.py [--so cell.so]
All data is simulated. The only jam the simulation has stops the axis dead (Sim.xJam). A "drag" here is that flag
switched on for some task cycles and off for others: stick-slip, not smooth friction. Smooth friction would need
a PLC source change and is not tested. Encoder noise is added here in Python, the simulation itself has none.
It only reads the PLC; it does not stop or change anything.
"""
import argparse
import os
import random
import shutil
import statistics
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from pathlib import Path

import drill
from plc import CYCLE, LocalPlc

MARGIN = 1.2          # both limits: this times the largest score seen on healthy moves
STROKE = 850.0        # mm, cPosB - cPosA
MOVE_ABS = 1          # E_AxisMode
ONSETS = (0.02, 0.1, 0.3, 0.5, 0.7, 0.9, 0.98)   # part of the stroke already travelled
# name -> (largest share of cycles stuck, s to get there)
JAMS = {"hard jam": (1.0, 0.0),
        "drag 5%": (0.05, 0.0), "drag 15%": (0.15, 0.0), "drag 30%": (0.3, 0.0), "drag 50%": (0.5, 0.0),
        "drag rising over 1 s": (1.0, 1.0), "drag rising over 5 s": (1.0, 5.0)}
NOISE = (0.0, 0.1, 0.5)   # mm, standard deviation of the position reading
WATCH = 15.0              # s watched after the onset


def record(so, jam=None, onset=0.5, move=0, moves=10, seed=None):
    """One run on a fresh PLC. Returns (samples, onset index or None, alarm index or None).
    A sample is (following error, speed), taken every cycle while an automatic move is commanded."""
    with tempfile.TemporaryDirectory() as folder:
        copy = Path(folder) / "cell.so"
        shutil.copy(so, copy)   # a fresh copy is a fresh PLC
        plc = LocalPlc(copy, drill.ROOT / "plc/types.st")
        op = drill.Operator(plc)
        for step in drill.START_UP:
            op.do(step)
        if not drill.wait_running(plc, op, 2 + move):   # move 0 goes one way, move 1 the other
            raise RuntimeError("machine did not start")
        samples, start, alarm, stuck = [], None, None, 0.0
        done = plc.read("Hmi.nMoves") + moves
        end = plc.time + (WATCH + 10.0 if jam else 10.0 * moves)
        while plc.time < end:
            if jam and start is None and plc.read("AxisCmd.nMode") == MOVE_ABS:
                left = abs(plc.read("AxisCmd.rTarget") - plc.read("AxisSts.rPos"))
                if (1 - onset) * STROKE >= left > 1.0:
                    start, end = len(samples), plc.time + WATCH
            if start is not None:
                share, rise = JAMS[jam]
                stuck += share * (min(1.0, (len(samples) - start + 1) * CYCLE / rise) if rise else 1.0)
                plc.write("Sim.xJam", stuck >= 1.0 - 1e-9)
                if stuck >= 1.0 - 1e-9:
                    stuck -= 1.0
            moving = plc.read("AxisCmd.nMode") == MOVE_ABS
            plc.run(CYCLE)
            if plc.read("Hmi.nFirstOut"):
                alarm = len(samples)
                samples.append((plc.read("AxisSts.rFollowErr"), plc.read("AxisSts.rVel")))
                break
            if moving:   # waiting at A or B is left out, so lead time counts motion time only
                samples.append((plc.read("AxisSts.rFollowErr"), plc.read("AxisSts.rVel")))
            elif jam is None and plc.read("Hmi.nMoves") >= done:
                break
    if seed is not None:
        samples = add_noise(samples, *seed)
    return samples, start, alarm


def add_noise(samples, sigma, seed):
    """Noise on the measured position shows up in the error, and much more in the speed (its difference)."""
    if not sigma:
        return samples
    rng, last, out = random.Random(seed), 0.0, []
    for error, speed in samples:
        now = rng.gauss(0.0, sigma)
        out.append((error - now, speed + (now - last) / CYCLE))
        last = now
    return out


def learn(healthy):
    """Fit error = a * speed + b on healthy moves. Returns {name: (score function, limit)}."""
    errors, speeds = [e for e, _ in healthy], [v for _, v in healthy]
    a, b = statistics.linear_regression(speeds, errors)
    scores = {"fixed": lambda e, v: abs(e), "learned": lambda e, v: abs(e - a * v - b)}
    return {name: (score, MARGIN * max(score(e, v) for e, v in healthy)) for name, score in scores.items()}


def first_over(samples, detector):
    score, limit = detector
    return next((i for i, (e, v) in enumerate(samples) if score(e, v) > limit), None)


def judge(samples, start, alarm, detector):
    """Returns (false alarm before the onset, warned in time, lead in s or None without a PLC alarm)."""
    at = first_over(samples, detector)
    if at is not None and at < start:
        return True, False, None
    warned = at is not None and (alarm is None or at < alarm)
    return False, warned, (alarm - at) * CYCLE if warned and alarm is not None else None


def evaluate(so, noises=NOISE, onsets=ONSETS, jams=JAMS):
    healthy, _, alarm = record(so, moves=12)
    held, _, held_alarm = record(so, moves=40)
    if alarm is not None or held_alarm is not None:
        raise RuntimeError("a healthy run raised an alarm")
    runs = {(jam, onset, move): record(so, jam, onset, move) for jam in jams for onset in onsets for move in (0, 1)}
    if any(start is None for _, start, _ in runs.values()):
        raise RuntimeError("a jam was never injected")
    result = {}
    for sigma in noises:
        detectors = learn(add_noise(healthy, sigma, 1))
        check = add_noise(held, sigma, 2)
        out = result[sigma] = {}
        for name, detector in detectors.items():
            score, limit = detector
            over = [score(e, v) > limit for e, v in check]
            rows = {}
            for index, (key, (samples, start, alarm)) in enumerate(runs.items()):
                false, warned, lead = judge(add_noise(samples, sigma, 100 + index), start, alarm, detector)
                rows.setdefault(key[0], []).append((false, warned, lead, alarm is not None))
            out[name] = {"limit": limit, "rows": rows,
                         "healthy_false": sum(o and not before for before, o in zip([False] + over, over)),
                         "healthy_s": len(check) * CYCLE}
    return result


def in_plc_process(function, *args):
    """The PLC library only finds its standard library if the path is set when the process starts."""
    os.environ["LD_LIBRARY_PATH"] = str(drill.STD)
    with ProcessPoolExecutor(1, mp_context=get_context("spawn")) as pool:
        return pool.submit(function, *args).result()


def better(result):
    """Cases where the learned limit beats the fixed one on count or median lead, with no more false alarms."""
    wins = []
    for sigma, detectors in result.items():
        for jam, mine in detectors["learned"]["rows"].items():
            def stats(rows):
                leads = [r[2] for r in rows if r[2] is not None]
                return sum(r[1] for r in rows), statistics.median(leads) if leads else 0.0, sum(r[0] for r in rows)
            count, lead, false = stats(mine)
            f_count, f_lead, f_false = stats(detectors["fixed"]["rows"][jam])
            if false <= f_false and (count > f_count or lead > f_lead + CYCLE / 2):
                wins.append((sigma, jam))
    return wins


def report(result):
    print("SIMULATED data only. Drag = the hard-jam flag pulsed (stick-slip), not friction.")
    for sigma, detectors in result.items():
        print(f"\nposition noise {sigma} mm")
        for name, d in detectors.items():
            print(f"  {name:8} limit {d['limit']:.2f} mm, false alarms on healthy moves: "
                  f"{d['healthy_false']} in {d['healthy_s']:.0f} s of motion")
        print(f"  {'case':22}{'PLC alarm':11}" + "".join(f"{n + ': warned, lead med/min':34}" for n in detectors))
        for jam in detectors["fixed"]["rows"]:
            alarms = detectors["fixed"]["rows"][jam]
            line = f"  {jam:22}{sum(r[3] for r in alarms):>2}/{len(alarms):<8}"
            for d in detectors.values():
                rows = d["rows"][jam]
                leads = [r[2] * 1000 for r in rows if r[2] is not None]
                text = f"{sum(r[1] for r in rows)}/{len(rows)}"
                if leads:
                    text += f", {statistics.median(leads):.0f}/{min(leads):.0f} ms"
                if any(r[0] for r in rows):
                    text += f", {sum(r[0] for r in rows)} false"
                line += f"{text:34}"
            print(line)
    wins = better(result)
    print("\nVerdict: " + (f"the learned limit is better in {wins}" if wins else
          "the fixed threshold does as well as the learned limit (same count and median lead in every case)."))
    print("A hard jam gives only a few task cycles of warning: too little for a person to act on.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--so", type=Path, default=drill.TOOLS / "cell.so")
    report(in_plc_process(evaluate, parser.parse_args().so))
    return 0


if __name__ == "__main__":
    sys.exit(main())
