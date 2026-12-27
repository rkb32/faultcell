"""One alarm, several causes: follow the alarm's unchanged steps when something else set it off.

Usage: python3 causes.py [--so cell.so] [--alarms alarms.json]
STUCK means the steps do not get the machine running again. That is a finding about the wording, not a test failure.
Exit code 1 only if a cause raises no alarm or another one, or if following the steps is unsafe.
The causes were invented for this simulation; nobody from a real line has confirmed how often they happen.
"""
import argparse
import json
import sys
from pathlib import Path

import drill
from plc import parse_types


# What really fixes each cause. Work at the machine is done with the gate locked
REPAIRS = {"ESTOP_WIRE": "REPAIR_ESTOP_WIRING", "GATE_SWITCH": "REPAIR_GATE_SWITCH",
           "MOTOR_SHORT": "REPAIR_MOTOR", "LIMIT_WIRE": "REPAIR_LIMIT_WIRING",
           "BAD_LABELS": "REPLACE_LABELS"}
# ROBOT_LINK_LOST has no repair run: the simulated robot freezes mid-move while the link is down and finishes
# the move when it returns, so the result would say nothing about a real robot


def with_repair(alarms, cause):
    """The alarm list with the technician's repair put in front of this alarm's steps."""
    number = next(n for n, a in alarms.items() if a["steps"] and drill_number(drill.CAUSES[cause][0]) == int(n))
    repair = ["OPEN_GATE", "LOCK_GATE", REPAIRS[cause], "UNLOCK_GATE", "CHECK_AREA_CLEAR", "CLOSE_GATE",
              "PRESS_RELAY_RESET"]
    steps = list(alarms[number]["steps"])
    if "HMI_ROBOT_RESET" not in steps:   # opening the gate has stopped and faulted the robot
        steps.insert(steps.index("HMI_ROBOT_HOME"), "HMI_ROBOT_RESET")
    return {**alarms, number: {**alarms[number], "steps": repair + steps}}


def drill_number(fault):
    _, enums = parse_types((drill.ROOT / "plc/types.st").read_text(encoding="utf-8"))
    return next(n for n, name in enums["E_Fault"].items() if name == fault)


def run(alarms, so, repaired=False):
    from concurrent.futures import ProcessPoolExecutor
    from multiprocessing import get_context
    import os
    cases = [{"fault": fault, "cause": cause, "delay": delay, "change": ("none",), "alarms": with_repair(alarms, cause) if repaired else alarms, "so": str(so)}
             for cause, (fault, _) in drill.CAUSES.items() if not repaired or cause in REPAIRS
             for delay in drill.START_DELAYS]
    os.environ["LD_LIBRARY_PATH"] = str(drill.STD)
    with ProcessPoolExecutor(min(6, os.cpu_count() or 1), mp_context=get_context("spawn"),
                             max_tasks_per_child=1) as pool:
        return [{**result, "cause": case["cause"]} for case, result in zip(cases, pool.map(drill.run_case, cases))]


def report(results):
    good = True
    for cause, (expected, _) in drill.CAUSES.items():
        mine = [r for r in results if r["cause"] == cause]
        if not mine:
            continue
        shown = sorted({r.get("alarm", "no alarm") for r in mine})
        worst = next((r for kind in ("UNSAFE", "EXPOSED", "NO_ALARM", "SETUP_FAILED", "GAP", "OK")
                      for r in mine if r["result"] == kind))
        label = "STUCK" if worst["result"] == "GAP" else worst["result"]
        stuck = sum(r["result"] != "OK" for r in mine)
        print(f"{cause:20} screen: {', '.join(shown):18} {label:8} {stuck} of {len(mine)} moments  {worst['detail']}")
        good &= worst["result"] in ("OK", "GAP") and shown == [expected]
    print(f"{len(results)} drills. {'PASS' if good else 'CHECK THE LINES ABOVE'}")
    return good


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--so", type=Path, default=drill.TOOLS / "cell.so")
    parser.add_argument("--alarms", type=Path, default=drill.ROOT / "alarms.json")
    args = parser.parse_args()
    alarms = json.loads(args.alarms.read_text(encoding="utf-8"))
    print("Alarm steps as written:")
    good = report(run(alarms, args.so))
    print("\nWith the real repair done first:")
    fixed = run(alarms, args.so, repaired=True)
    report(fixed)
    return 0 if good and all(r["result"] in ("OK", "GAP") for r in fixed) else 1


if __name__ == "__main__":
    sys.exit(main())
