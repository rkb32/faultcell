"""On TwinCAT: the cases that once stopped the machine with no alarm.

A jam just short of a target (too small for the following-error limit), the robot's at-home signal dropping or
flickering, and a drive that does not do what it is told. Run on the TwinCAT machine; appends one line per case to results/tc_silent.jsonl."""
import json
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "drill"))

from drill import START_UP, Operator, wait_running  # noqa: E402
from tc_drill import TwinCatPlc                     # noqa: E402

OUT = ROOT / "commissioning" / "results" / "tc_silent.jsonl"
FOLLOWING, ROBOT, ABORTED, NOT_AT_HOME, DRIVE = 4, 8, 9, 13, 14
NOT_HOMED = 3   # E_Block


def until(condition, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if condition():
            return True
    return False


def flicker(plc, good, period, tag="Sim.xHomeSignalLost"):
    """A loose wire, until the alarm shows or 30 s pass. Left broken afterwards, as it is not repaired."""
    end = time.monotonic() + 30
    while time.monotonic() < end and not plc.read("Hmi.nFirstOut"):
        plc.write(tag, True)
        time.sleep(period - good)
        plc.write(tag, False)
        time.sleep(good)
    plc.write(tag, True)


def drive_case(plc, op, what):
    """Returns the alarm the case must end with."""
    for step in START_UP[:{"reset": 5, "homing dead": 4, "homing lost": 4}.get(what, len(START_UP))]:
        op.do(step)
    if what == "reset":
        plc.write("Sim.xDriveDead", True)
        plc.write("Hmi.xCmdReset", True)
        return DRIVE
    if what == "homing dead":
        plc.write("Sim.xDriveDead", True)
        plc.write("Hmi.xCmdHome", True)
        return DRIVE
    if what == "homing lost":
        plc.write("Hmi.xCmdHome", True)
        if not until(lambda: abs(plc.read("AxisSts.rVel")) > 20, 20):
            raise RuntimeError("homing never moved the axis")
        plc.write("Sim.xHomeSignalLost", True)
        return NOT_AT_HOME
    if not wait_running(plc, op, 2) or not until(lambda: abs(plc.read("AxisSts.rVel")) > 100, 60):
        raise RuntimeError("the axis never moved")
    if what == "dies":
        plc.write("Sim.xDriveDead", True)
        return DRIVE
    if what == "flickers":
        flicker(plc, 0.3, 0.6, "Sim.xDriveDead")
        return DRIVE
    plc.write("Sim.xDriveNoStop", True)
    if what == "no rest after stop":
        plc.write("Hmi.xCmdStop", True)
        return DRIVE
    plc.write("Sim.xRobotFault", True)
    return ROBOT


def case(plc, alarms, name, kind, value):
    plc.reset()
    op = Operator(plc)
    plc.run(0.5)
    short = None
    if kind == "drive":
        started = time.monotonic()
        expected = drive_case(plc, op, value)
    elif kind == "cold":   # the signal is already off at power-up
        expected = NOT_AT_HOME
        plc.write("Sim.xHomeSignalLost", True)
        started = time.monotonic()
        for step in START_UP[:4]:
            op.do(step)
    else:
        for step in START_UP:
            op.do(step)
        if not wait_running(plc, op, 2):
            return {"case": name, "result": "BAD_START"}
        target = value if kind == "jam" else None

        def moving():
            return (abs(plc.read("AxisSts.rVel")) > 50
                    and (target is None or abs(plc.read("AxisCmd.rTarget") - target[0]) < 0.1))

        if not until(moving, 60):
            return {"case": name, "result": "NO_MOVE"}
        if kind == "jam":
            expected = FOLLOWING
            if not until(lambda: abs(plc.read("AxisSts.rPos") - target[0]) <= target[1], 30):
                return {"case": name, "result": "MISSED"}
            plc.write("Sim.xJam", True)
            started = time.monotonic()
        else:
            expected = NOT_AT_HOME
            started = time.monotonic()
            if kind == "lost":
                plc.write("Sim.xHomeSignalLost", True)
            else:
                flicker(plc, *value)
    alarmed = until(lambda: plc.read("Hmi.nFirstOut") != 0, 20)
    seconds = round(time.monotonic() - started, 2)
    if kind == "jam":
        short = round(abs(plc.read("AxisSts.rPos") - value[0]), 2)
    row = {"case": name, "alarm": plc.read("Hmi.nFirstOut"), "expected": expected, "seconds": seconds,
           "stopped_short_mm": short}
    plc.run(10.0 if value == "no rest after robot fault" else 1.0)   # the power is cut after 5 s
    ok = alarmed and row["alarm"] == expected and plc.read("Hmi.nState") == ABORTED
    if ok:
        op.settle()
        steps = [*alarms[str(expected)]["steps"], "HMI_RESET", "HMI_START"]
        if value == "no rest after robot fault":
            # The power cut loses the home position and alarm 8 has no Home step: Reset must say so (open point 26)
            for step in alarms[str(expected)]["steps"] + ["HMI_RESET"]:
                op.do(step)
            row["reset_refused_not_homed"] = plc.read("Hmi.nBlock") == NOT_HOMED
            ok = row["reset_refused_not_homed"]
            steps = ["HMI_HOME", "HMI_RESET", "HMI_START"]
        for step in steps:
            op.do(step)
        ok = ok and wait_running(plc, op, 2)
    row["violation"] = bool(plc.read("Mon.xViolation"))
    row["result"] = "PASS" if ok and not row["violation"] else "FAIL"
    return row


def main():
    plc = TwinCatPlc(ROOT / "plc/types.st")
    alarms = json.loads((ROOT / "alarms.json").read_text(encoding="utf-8"))
    cases = [(f"jam {s} mm short of {t:g}", "jam", (t, s)) for t in (100.0, 950.0) for s in (8.0, 5.0, 2.0, 1.0)]
    cases += [(f"at-home signal lost mid-move, try {i}", "lost", None) for i in (1, 2, 3)]
    cases += [(f"at-home signal good {g} s in every {p} s", "flicker", (g, p))
              for g, p in ((0.02, 0.5), (0.05, 1.0), (0.2, 1.5))]
    cases += [("at-home signal off from power-up", "cold", None)]
    cases += [(f"drive: {what}", "drive", what) for what in
              ("reset", "dies", "flickers", "no rest after stop", "homing dead", "homing lost", "no rest after robot fault")]
    if sys.argv[1:] == ["drive"]:
        cases = [c for c in cases if c[1] == "drive"]
    failed = 0
    OUT.parent.mkdir(exist_ok=True)
    with OUT.open("a", encoding="utf-8") as out:
        for name, kind, value in cases:
            try:
                row = case(plc, alarms, name, kind, value)
            except Exception as error:  # one broken case must not hide the others
                row = {"case": name, "result": "ERROR", "detail": repr(error)}
            row["at"] = datetime.now().isoformat(timespec="seconds")
            out.write(json.dumps(row) + "\n")
            out.flush()
            print(json.dumps(row), flush=True)
            failed += row["result"] != "PASS"
    print(f"{len(cases) - failed} of {len(cases)} passed", flush=True)
    raise SystemExit(failed > 0)


if __name__ == "__main__":
    main()
