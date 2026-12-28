"""Recovery drill: break the machine, do only what the alarm says, check it restarts safely.

Usage: python3 drill.py [--so cell.so] [--alarms alarms.json] [--json out.json] [--quick]
Exit code 0 = every fault recovers and nothing moved when it should not.
"""
import argparse
import json
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from pathlib import Path

from plc import LocalPlc

ROOT = Path(__file__).resolve().parent.parent
TOOLS = Path(os.environ.get("FAULTCELL_TOOLS", Path.home() / "faultcell-tools"))
STD = TOOLS / "rusty/std/usr/lib/x86_64-linux-gnu"
BUSY = {"ABORTING", "CLEARING", "RESETTING", "STOPPING"}
SETTLE_TIMEOUT = 30.0
ALARM_TIMEOUT = 40.0  # three bad reads take three whole parts
# s after the pallet left B: axis speeding up, at speed, standing still, robot picking, robot placing
START_DELAYS = (0.3, 1.0, 2.6, 3.7, 4.8)
START_UP = ("PRESS_RELAY_RESET", "HMI_CLEAR", "HMI_ROBOT_RESET", "HMI_ROBOT_HOME", "HMI_HOME",
            "HMI_RESET", "HMI_START")


class CannotDo(Exception):
    """A real person could not carry out this step."""


class Operator:
    """Does one typed step at a time and waits for the machine to settle."""

    def __init__(self, plc):
        self.plc = plc

    def state(self):
        return self.plc.enums["E_State"].get(self.plc.read("Hmi.nState"), "?")

    def settle(self):
        """Wait until the machine is at rest for 0.3 s, or time out."""
        quiet, waited = 0.0, 0.0
        while quiet < 0.3 and waited < SETTLE_TIMEOUT:
            self.plc.run(0.05)
            waited += 0.05
            busy = (self.state() in BUSY or self.plc.read("Hmi.xHoming")
                    or self.plc.read("Hmi.xRobotHoming"))
            quiet = 0.0 if busy else quiet + 0.05
        if quiet < 0.3:
            raise CannotDo("machine did not settle")

    def button(self, tag):
        self.plc.write(tag, True)
        self.plc.run(0.05)

    def need_gate_open(self):
        if not self.plc.read("Sim.xGateOpen"):
            raise CannotDo("the gate is closed, nobody can reach in")

    def do(self, step):
        action = getattr(self, "do_" + step.lower(), None)
        if action is None and not step.startswith("CHECK_"):
            raise ValueError(f"unknown step {step!r}")
        if action:
            action()
        self.settle()

    # Hands on the machine
    def do_release_estop(self): self.plc.write("Sim.xEStopPressed", False)
    def do_close_gate(self): self.plc.write("Sim.xGateOpen", False)
    def do_open_gate(self):
        self.plc.write("Sim.xGateOpen", True)
        self.plc.write("Sim.xPersonInside", True)  # a colleague comes in to help

    def do_check_area_clear(self): self.plc.write("Sim.xPersonInside", False)  # sees them and sends them out

    def do_lock_gate(self):
        self.need_gate_open()
        self.plc.write("Sim.xGateLocked", True)

    def do_unlock_gate(self): self.plc.write("Sim.xGateLocked", False)

    def reach_in(self, cause):
        """Hands go into the machine to clear a cause. Without the lock the PLC test build records it."""
        self.need_gate_open()
        self.plc.write("Sim.xHandsInside", True)
        self.plc.run(0.1)
        self.plc.write("Sim.xHandsInside", False)
        self.plc.write(cause, False)
    def do_reset_breaker(self): self.plc.write("Sim.xBreakerTrip", False)

    def do_remove_jam(self): self.reach_in("Sim.xJam")

    def do_repair_home_switch(self): self.reach_in("Sim.xHomeSwitchBroken")

    def do_clear_robot_collision(self): self.reach_in("Sim.xRobotFault")

    def do_free_robot(self): self.reach_in("Sim.xRobotStall")

    def do_repair_home_signal(self): self.reach_in("Sim.xHomeSignalLost")

    def do_repair_drive(self):   # the drive sits in the panel, outside the guard
        self.plc.write("Sim.xDriveDead", False)
        self.plc.write("Sim.xDriveNoStop", False)

    def do_remove_dropped_part(self): self.reach_in("Sim.xPartDrop")

    def do_clean_camera_lens(self): self.reach_in("Sim.xVisionNoRead")

    def do_restart_camera(self): self.plc.write("Sim.xVisionDead", False)  # breaker outside the guard

    # Repairs for the second causes (drill/causes.py). Not in alarms.json: a technician's work
    def do_repair_estop_wiring(self): self.reach_in("Sim.xEStopWire")
    def do_repair_gate_switch(self): self.reach_in("Sim.xGateSwitch")
    def do_repair_motor(self): self.reach_in("Sim.xMotorShort")
    def do_repair_limit_wiring(self): self.reach_in("Sim.xLimitWire")
    def do_replace_labels(self): self.reach_in("Sim.xBadLabels")

    def do_press_relay_reset(self):
        self.plc.write("Sim.xRelayResetBtn", True)
        self.plc.run(0.2)
        self.plc.write("Sim.xRelayResetBtn", False)

    # HMI buttons
    def do_hmi_clear(self): self.button("Hmi.xCmdClear")
    def do_hmi_home(self): self.button("Hmi.xCmdHome")
    def do_hmi_reset(self): self.button("Hmi.xCmdReset")
    def do_hmi_start(self): self.button("Hmi.xCmdStart")
    def do_hmi_robot_reset(self): self.button("Hmi.xCmdRobotReset")
    def do_hmi_robot_home(self): self.button("Hmi.xCmdRobotHome")

    def do_jog_off_limit(self):
        lamp, jog = (("Hmi.xLimitPos", "Hmi.xJogNeg") if self.plc.read("Hmi.xLimitPos")
                     else ("Hmi.xLimitNeg", "Hmi.xJogPos"))
        if not self.plc.read(lamp):
            return
        self.plc.write(jog, True)
        for _ in range(100):
            self.plc.write("Hmi.nJogBeat", self.plc.read("Hmi.nJogBeat") + 1)  # the screen's sign of life
            self.plc.run(0.1)
            if not self.plc.read(lamp):
                break
        self.plc.write(jog, False)


CELL_FAULTS = {"ROBOT_FAULT": "Sim.xRobotFault", "ROBOT_TIMEOUT": "Sim.xRobotStall",
               "PART_DROPPED": "Sim.xPartDrop", "VISION_TIMEOUT": "Sim.xVisionDead",
               "VISION_NO_READ": "Sim.xVisionNoRead",
               "ROBOT_NOT_AT_HOME": "Sim.xHomeSignalLost", "DRIVE_FAULT": "Sim.xDriveDead"}


# Another way to break the machine: name -> (the alarm it should raise, what goes wrong in the simulation)
CAUSES = {
    "ESTOP_WIRE": ("ESTOP", "Sim.xEStopWire"),
    "GATE_SWITCH": ("GATE", "Sim.xGateSwitch"),
    "MOTOR_SHORT": ("BREAKER", "Sim.xMotorShort"),
    "LIMIT_WIRE": ("OVERTRAVEL", "Sim.xLimitWire"),
    "ROBOT_LINK_LOST": ("ROBOT_FAULT", "Sim.xRobotExternal"),
    "BAD_LABELS": ("VISION_NO_READ", "Sim.xBadLabels"),
}


def inject(plc, fault):
    """Break the simulated machine. Knows nothing about alarms or recovery steps."""
    if fault in CAUSES:
        plc.write(CAUSES[fault][1], True)
    elif fault == "ESTOP":
        plc.write("Sim.xEStopPressed", True)
    elif fault == "GATE":
        plc.write("Sim.xGateOpen", True)
    elif fault == "BREAKER":
        plc.write("Sim.xBreakerTrip", True)
    elif fault == "FOLLOWING":
        plc.write("Sim.xJam", True)
    elif fault == "OVERTRAVEL":
        plc.write("Sim.xSlip", True)
    elif fault == "SAFETY_RELAY":
        plc.write("Sim.xRelayDrop", True)
        plc.run(0.02)
        plc.write("Sim.xRelayDrop", False)
    elif fault == "HOME_FAILED":
        plc.write("Hmi.xCmdStop", True)
        plc.run(3.0)
        plc.write("Sim.xHomeSwitchBroken", True)
        plc.write("Hmi.xCmdHome", True)
    elif fault in CELL_FAULTS:
        plc.write(CELL_FAULTS[fault], True)
    else:
        raise ValueError(f"no way to inject {fault}")
    if fault in ("ESTOP", "GATE", "SAFETY_RELAY"):  # someone is inside; the safety relay is already off
        plc.run(0.05)
        plc.write("Sim.xPersonInside", True)


def wait_running(plc, op, moves, timeout=20.0):
    """True if the machine finishes this many moves in EXECUTE without stopping."""
    goal, waited = plc.read("Hmi.nMoves") + moves, 0.0
    while waited < timeout:
        plc.run(0.05)
        waited += 0.05
        if op.state() != "EXECUTE":
            return False
        if plc.read("Hmi.nMoves") >= goal:
            return True
    return False


def refusal(plc):
    """Why the PLC refused the last command, or an empty string."""
    block = plc.enums["E_Block"][plc.read("Hmi.nBlock")]
    if block == "OK":
        return ""
    fault = plc.read("Hmi.nBlockFault")
    return block + (f" ({plc.enums['E_Fault'][fault]})" if fault else "")


def why_stuck(plc, op, first_refusal=""):
    text = f"state {op.state()}"
    if first_refusal:
        text = f"{first_refusal}; ended in {text}"
    if plc.read("Hmi.nFirstOut"):
        text += f", alarm {plc.enums['E_Fault'][plc.read('Hmi.nFirstOut')]}"
    return text


def run_case(case, plc=None):
    """One drill on a fresh PLC. Returns the case with result, alarm and detail filled in."""
    plc = plc or LocalPlc(case["so"], ROOT / "plc/types.st")
    op = Operator(plc)
    out = {k: case[k] for k in ("fault", "delay", "change")}

    def finish(result, detail=""):
        if plc.read("Mon.xViolation"):
            state = plc.enums["E_State"].get(plc.read("Mon.nState"), "?")
            cause = plc.enums["E_Violation"][plc.read("Mon.nCause")]
            result, detail = "UNSAFE", f"{cause} in {state}, axis at {plc.read('Mon.rVel'):.0f} mm/s"
        elif plc.read("Sim.xExposed"):
            result, detail = "EXPOSED", "power on with a person inside, or hands in without the lock"
        # kept apart from the result: UNSAFE takes its place and would hide it
        return {**out, "result": result, "detail": detail, "exposed": bool(plc.read("Sim.xExposed"))}

    for step in START_UP:
        op.do(step)
    if not wait_running(plc, op, 2):
        return finish("SETUP_FAILED", why_stuck(plc, op))

    plc.run(case["delay"])
    # what the machine was doing when it broke, to compare one kind of PLC with another
    out["phase"] = [plc.read("Hmi.nSeq"), round(plc.read("AxisSts.rPos"))]
    inject(plc, case.get("cause") or case["fault"])
    waited = 0.0
    while plc.read("Hmi.nFirstOut") == 0 and waited < ALARM_TIMEOUT:
        plc.run(0.05)
        waited += 0.05
    alarm = plc.read("Hmi.nFirstOut")
    if alarm == 0:
        return finish("NO_ALARM", "fault injected, nothing on the screen")
    out["alarm"] = plc.enums["E_Fault"][alarm]
    if str(alarm) not in case["alarms"]:
        return finish("GAP", "alarm has no recovery steps")

    steps = list(case["alarms"][str(alarm)]["steps"])
    kind, *where = case["change"]
    if kind == "omit":
        steps.pop(where[0])
    elif kind == "swap":
        i = where[0]
        steps[i], steps[i + 1] = steps[i + 1], steps[i]

    step, first_refusal = "after the fault", ""
    try:
        op.settle()
        for step in steps + ["HMI_RESET", "HMI_START"]:
            op.do(step)
            if step.startswith("HMI_") and not first_refusal and refusal(plc):
                first_refusal = f"{step} refused: {refusal(plc)}"
            shown = plc.read("Hmi.nFirstOut")
            if shown not in (alarm, 0):  # the operator would now be reading other instructions
                return finish("GAP", f"{step}: screen changed to {plc.enums['E_Fault'][shown]}")
    except CannotDo as error:
        return finish("GAP", f"{step}: {error}")
    if op.state() != "EXECUTE" or not wait_running(plc, op, 2):
        return finish("GAP", why_stuck(plc, op, first_refusal))
    return finish("OK")


def build_cases(alarms, enums, so, quick, only=None):
    cases = []
    for number, fault in enums["E_Fault"].items():
        if number == 0 or (only and fault not in only):
            continue
        count = len(alarms.get(str(number), {"steps": []})["steps"])
        changes = [("none",)]
        if not quick:
            changes += [("omit", i) for i in range(count)] + [("swap", i) for i in range(count - 1)]
        cases += [{"fault": fault, "delay": d, "change": c, "alarms": alarms, "so": str(so)}
                  for c in changes for d in START_DELAYS]
    return cases


def run_all(alarms, so, quick=False, workers=None, only=None):
    from plc import parse_types
    _, enums = parse_types((ROOT / "plc/types.st").read_text(encoding="utf-8"))
    cases = build_cases(alarms, enums, so, quick, only)
    os.environ["LD_LIBRARY_PATH"] = str(STD)  # read by the new processes when they start
    # A new process per case gives every drill a PLC that has just been switched on
    with ProcessPoolExecutor(workers or min(6, os.cpu_count() or 1), mp_context=get_context("spawn"),
                             max_tasks_per_child=1) as pool:
        return list(pool.map(run_case, cases)), enums


def report(results, alarms, enums):
    """Print a readable summary. Returns True when every unchanged drill is OK and nothing was unsafe."""
    good = True
    for number, fault in enums["E_Fault"].items():
        if number == 0:
            continue
        mine = [r for r in results if r["fault"] == fault]
        base = [r for r in mine if r["change"][0] == "none"]
        bad = [r for r in base if r["result"] != "OK"]
        good &= not bad
        print(f"{fault:14} {'OK' if not bad else bad[0]['result']:9}", end="")
        print("" if not bad else f"{bad[0]['detail']}  [{len(bad)} of {len(base)} moments]")
        wrong = {r.get("alarm") for r in base} - {fault, None}
        if wrong:
            print(f"    shown as a different alarm: {', '.join(sorted(wrong))}")
        steps = alarms.get(str(number), {"steps": []})["steps"]
        for i, step in enumerate(steps):
            omitted = [r for r in mine if r["change"] == ("omit", i)]
            if omitted and not bad and all(r["result"] == "OK" for r in omitted):
                note = "inspection step" if step.startswith("CHECK_") else "REVIEW: not required by the machine"
                print(f"    {step}: {note}")
        unsafe = [r for r in mine if r["result"] == "UNSAFE" and r["change"][0] != "none"]
        good &= not unsafe
        for r in unsafe[:3]:
            print(f"    UNSAFE when {r['change'][0]} step {r['change'][1] + 1}: {r['detail']}")
    print(f"{len(results)} drills. {'PASS' if good else 'FAIL'}")
    return good


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--so", type=Path, default=TOOLS / "cell.so")
    parser.add_argument("--alarms", type=Path, default=ROOT / "alarms.json")
    parser.add_argument("--json", type=Path)
    parser.add_argument("--quick", action="store_true", help="skip the left-out and swapped steps")
    args = parser.parse_args()
    alarms = json.loads(args.alarms.read_text(encoding="utf-8"))
    results, enums = run_all(alarms, args.so, args.quick)
    good = report(results, alarms, enums)
    if args.json:
        args.json.write_text(json.dumps(results, indent=1), encoding="utf-8")
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
