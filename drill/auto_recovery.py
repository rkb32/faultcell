"""Which HMI recovery steps could the PLC press itself? Drills each one. Reports only, changes nothing in the PLC.

Usage: python3 auto_recovery.py [--so cell.so] [--alarms alarms.json] [--json out.json]
An automatic PLC cannot know which hand steps are finished, so each button is tried right after the fault and again
after every step until its written place, as "retry until accepted" logic would. Only HMI_ buttons are candidates:
hand work, guard, lock, safety reset and person-in-area checks stay with people, and so do HMI_RESET and HMI_START.
"Passes in simulation" is not "safe to automate"; the report says why.
"""
import argparse
import json
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from pathlib import Path

import drill

CANDIDATES = ("HMI_CLEAR", "HMI_ROBOT_RESET", "HMI_ROBOT_HOME", "HMI_HOME")
MOTION = {"HMI_ROBOT_HOME", "HMI_HOME"}   # pressing it moves the robot or the axis
NOT_PROVEN = """Why a pass here is not "safe to automate":
- The simulation has no real people, parts or wiring. It only knows the hazards written into it.
- The motion monitor counts a button bit as a person's fresh press, so it cannot object to the PLC pressing it.
- A real cell needs a risk assessment and a safety engineer. Recovery must not restart the machine by itself.
- HMI_CLEAR also silences the horn, and clearing by itself can hide a fault that keeps coming back."""


def automate(steps, button):
    """The written steps, with the PLC also trying this button after the fault and after every earlier step."""
    last = max(i for i, step in enumerate(steps) if step == button)
    out = [button]
    for i, step in enumerate(steps):
        if i < last and step != button:
            out += [step, button]
        elif i >= last:
            out.append(step)
    return out


def run_watched(case):
    """drill.run_case, also noting how many hand steps were still to do when the button blanked the screen."""
    hidden, done, broken = [0], [], []

    class Watched(drill.Operator):
        def do(self, step):
            before = self.plc.read("Hmi.nFirstOut")
            super().do(step)
            if not broken:   # the start-up steps come before the fault and are not counted
                return
            done.append(step)
            if step == case["button"] and before and not self.plc.read("Hmi.nFirstOut"):
                written = next(a for a in case["alarms"].values() if a["name"] == case["name"])["steps"]
                hidden.append(sum(not s.startswith("HMI_") for s in written[len(done):]))

    def inject(plc, fault):
        broken.append(fault)
        originals[1](plc, fault)

    originals = drill.Operator, drill.inject
    drill.Operator, drill.inject = Watched, inject
    try:
        result = drill.run_case(case)
    finally:
        drill.Operator, drill.inject = originals
    return {**result, "button": case["button"], "cause": case["cause"], "hidden": max(hidden)}


def build_cases(alarms, enums, so, delays, only=None):
    numbers = {name: number for number, name in enums["E_Fault"].items()}
    # every alarm's usual cause, plus the second causes drill.py knows about
    breaks = [(name, None) for number, name in enums["E_Fault"].items() if number]
    breaks += [(fault, cause) for cause, (fault, _) in getattr(drill, "CAUSES", {}).items()]
    cases = []
    for fault, cause in breaks:
        number = str(numbers[fault])
        if number not in alarms or (only and fault not in only):
            continue
        steps = alarms[number]["steps"]
        for button in [None] + [b for b in CANDIDATES if b in steps]:
            changed = alarms if button is None else {**alarms, number: {**alarms[number],
                                                                       "steps": automate(steps, button)}}
            cases += [{"fault": fault, "name": alarms[number]["name"], "cause": cause, "button": button, "delay": delay, "change": ("none",),
                       "alarms": changed, "so": str(so)} for delay in delays]
    return cases


def run_all(alarms, so, delays=drill.START_DELAYS, only=None):
    from plc import parse_types
    _, enums = parse_types((drill.ROOT / "plc/types.st").read_text(encoding="utf-8"))
    os.environ["LD_LIBRARY_PATH"] = str(drill.STD)
    with ProcessPoolExecutor(min(6, os.cpu_count() or 1), mp_context=get_context("spawn"),
                             max_tasks_per_child=1) as pool:
        return list(pool.map(run_watched, build_cases(alarms, enums, so, delays, only)))


def verdicts(results):
    """One (alarm, button, verdict, reason) per button. Causes the written steps cannot fix are not counted."""
    stuck = {(r["fault"], r["cause"]) for r in results if r["button"] is None and r["result"] != "OK"}
    out = []
    for fault, button in dict.fromkeys((r["fault"], r["button"]) for r in results if r["button"]):
        tried = [r for r in results if (r["fault"], r["button"]) == (fault, button)]
        mine = [r for r in tried if (r["fault"], r["cause"]) not in stuck
                or r["result"] in ("UNSAFE", "EXPOSED")]   # danger counts even where the steps do not recover
        bad = [r for r in mine if r["result"] != "OK"]
        hidden = max((r["hidden"] for r in mine), default=0)
        if not mine:
            verdict, reason = "NOT TESTED", "the written steps themselves do not recover"
        elif button == "HMI_CLEAR" and hidden:
            verdict, reason = "NO", f"alarm leaves the screen with {hidden} hand steps still to do"
            if bad:
                reason += f", then {bad[0]['detail']}"
        elif bad:
            verdict, reason = "NO", f"{bad[0]['result']}: {bad[0]['detail']} ({len(bad)} of {len(mine)} drills)"
        elif button in MOTION:
            verdict, reason = "KEEP MANUAL", "passed the drills, but it starts motion nobody asked for"
        else:
            verdict, reason = "REVIEW", "passed the drills; candidate for engineering review only"
        out.append((fault, button, verdict, reason))
    return out, sorted(stuck, key=str)


def report(results):
    rows, stuck = verdicts(results)
    print("SIMULATED machine. Nothing in the PLC was changed.")
    for fault, button, verdict, reason in rows:
        print(f"{fault:18} {button:16} {verdict:12} {reason}")
    for fault, cause in stuck:
        print(f"Left out: {fault} from {cause or 'its usual cause'}, the written steps do not recover it.")
    count = {v: sum(r[2] == v for r in rows) for v in ("REVIEW", "KEEP MANUAL", "NO", "NOT TESTED")}
    print(f"{len(results)} drills. " + ", ".join(f"{v}: {n}" for v, n in count.items()))
    print(NOT_PROVEN)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--so", type=Path, default=drill.TOOLS / "cell.so")
    parser.add_argument("--alarms", type=Path, default=drill.ROOT / "alarms.json")
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    results = run_all(json.loads(args.alarms.read_text(encoding="utf-8")), args.so)
    report(results)
    if args.json:
        args.json.write_text(json.dumps(verdicts(results)[0], indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
