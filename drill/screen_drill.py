"""The recovery drill through the Ignition screens, on a running TwinCAT PLC.

The fault is injected over ADS. After that the operator only has the screen: the steps are read from the Recovery page,
the screen buttons are clicked in a real browser, and only the hands-on steps act on the simulated hardware.
Then two tests of the Stop button. The faults also cover jogging off both end limits (see LIMIT_END).
Usage (on the TwinCAT machine): python screen_drill.py --out screen.jsonl [--only ESTOP|STOP_MOVING|STOP_IDLE]
"""
import argparse
import json
import time

from playwright.sync_api import sync_playwright

from drill import ALARM_TIMEOUT, ROOT, START_UP, CannotDo, Operator, inject, wait_running
from tc_drill import TwinCatPlc

URL = "http://localhost:8088/data/perspective/client/faultcell"
FAULTS = ("ESTOP", "GATE", "BREAKER", "FOLLOWING", "OVERTRAVEL", "HOME_FAILED", "SAFETY_RELAY", "ROBOT_FAULT",
          "ROBOT_TIMEOUT", "PART_DROPPED", "VISION_TIMEOUT", "VISION_NO_READ",
          "ROBOT_NOT_AT_HOME", "DRIVE_FAULT")
# The end limit each of these leaves the pallet on: a slip overshoots the exit, a dead home switch runs past home
LIMIT_END = {"OVERTRAVEL": "far", "HOME_FAILED": "home"}
BUTTONS = {"HMI_CLEAR": "Clear", "HMI_HOME": "Home", "HMI_ROBOT_RESET": "Robot reset",
           "HMI_ROBOT_HOME": "Robot home", "HMI_RESET": "Reset", "HMI_START": "Start"}
# The wording on the screen, back to the thing a person would then do
WORDS = {
    "Breaker off and locked, check there is no voltage, repair the drive, unlock, breaker on. Do not reach in: if the axis is stuck, call maintenance": "REPAIR_DRIVE",
    "Check that nobody is inside the guarded area": "CHECK_AREA_CLEAR",
    "Turn the E-stop button to release it": "RELEASE_ESTOP",
    "Open the guard gate": "OPEN_GATE",
    "Leave the guarded area and close the gate": "CLOSE_GATE",
    "Hang your personal lock on the open gate": "LOCK_GATE",
    "Take your lock off the gate": "UNLOCK_GATE",
    "Keep the breaker off and lock it off before touching anything, then check the motor, cable and load. Do not reach past the guard: call maintenance": "CHECK_MOTOR",
    "Switch the motor breaker back on": "RESET_BREAKER",
    "Remove what blocks the pallet": "REMOVE_JAM",
    "Clean or replace the home switch": "REPAIR_HOME_SWITCH",
    "Find out why the safety relay dropped: supply, wiring, contactor feedback": "CHECK_RELAY",
    "Remove what the robot hit and check the gripper": "CLEAR_ROBOT_COLLISION",
    "Find and remove what stopped the robot": "FREE_ROBOT",
    "Check where the arm is: if it is not at home, the signal is right": "CHECK_ROBOT_POSITION",
    "If the arm is at home, repair its signal: output, cable, input": "REPAIR_HOME_SIGNAL",
    "Take out the dropped part and check the gripper": "REMOVE_DROPPED_PART",
    "Switch the camera off and on, then wait for its ready light": "RESTART_CAMERA",
    "Clean the camera lens, then check the light and the labels": "CLEAN_CAMERA_LENS",
    "Press and release the safety reset button": "PRESS_RELAY_RESET",
    "Manual screen: hold the jog button that leads away from the limit": "JOG_OFF_LIMIT",
    "Press Clear": "HMI_CLEAR",
    "Press Home and wait until the axis is homed": "HMI_HOME",
    "Press Robot reset": "HMI_ROBOT_RESET",
    "Press Robot home and wait until the robot is at home": "HMI_ROBOT_HOME",
    "Press Reset": "HMI_RESET",
    "Press Start": "HMI_START",
}


def button(page, label):
    return page.get_by_role("button", name=label, exact=True)


def press(page, label, wait=20.0):
    """Click a screen button as soon as the screen lets the operator."""
    end = time.time() + wait
    while time.time() < end:
        if button(page, label).is_enabled():
            button(page, label).click()
            return
        time.sleep(0.2)
    raise CannotDo(f"the {label} button stayed greyed out")


def listed_steps(page):
    """The step codes in the order the Recovery page shows them."""
    found = []
    for words, code in WORDS.items():
        for element in page.get_by_text(words, exact=True).all():
            found.append((element.bounding_box()["y"], code))
    return [code for _, code in sorted(found)]


def jog_off_limit(manual, plc):
    """Hold the button that leads away from the limit. Returns which end, which button and how far it moved."""
    lamps = {"far": (manual.get_by_text("Limit, far end: reached", exact=True), "Jog toward home"),
             "home": (manual.get_by_text("Limit, home end: reached", exact=True), "Jog away from home")}
    on, deadline = [], time.time() + 5
    while not on and time.time() < deadline:
        time.sleep(0.2)
        on = [end for end, (lamp, _) in lamps.items() if lamp.count()]
    if len(on) != 1:
        raise CannotDo(f"expected one limit lamp on the Manual screen, saw {on or 'none'}")
    lamp, label = lamps[on[0]]
    deadline = time.time() + 10  # the lamp and the button update separately
    while not button(manual, label).is_enabled():
        if time.time() > deadline:
            raise CannotDo(f"the {label} button is greyed out")
        time.sleep(0.2)
    before = plc.read("AxisSts.rPos")
    button(manual, label).hover()
    manual.mouse.down()
    deadline = time.time() + 10
    while lamp.count() and time.time() < deadline:
        time.sleep(0.1)
    manual.mouse.up()
    if lamp.count():
        raise CannotDo("still on the limit after 10 s of jogging")
    time.sleep(0.5)  # the release reaches the PLC and the axis stops
    jog = {"end": on[0], "button": label, "mm": round(abs(plc.read("AxisSts.rPos") - before), 1)}
    print(f"jog off the {jog['end']} end limit: {label}, {jog['mm']} mm", flush=True)
    return jog


def do(step, page, manual, op, jogs=None):
    if step in BUTTONS:
        press(page, BUTTONS[step])
        time.sleep(0.7)  # screen to PLC
        op.settle()
    elif step == "JOG_OFF_LIMIT":
        jog = jog_off_limit(manual, op.plc)
        if jogs is not None:
            jogs.append(jog)
        op.settle()
    else:
        op.do(step)


def run(fault, plc, page, manual):
    op = Operator(plc)
    out = {"fault": fault}
    step = "start-up"
    try:
        plc.reset()
        time.sleep(3.0)  # OPC UA picks the PLC up again
        for step in START_UP:
            do(step, page, manual, op)
        if not wait_running(plc, op, 2):
            return {**out, "result": "SETUP_FAILED", "detail": op.state()}
        inject(plc, fault)
        end = time.time() + ALARM_TIMEOUT
        while not plc.read("Hmi.nFirstOut") and time.time() < end:
            time.sleep(0.05)
        if not plc.read("Hmi.nFirstOut"):
            return {**out, "result": "NO_ALARM", "detail": ""}
        started = time.time()
        steps, end = [], time.time() + 15
        while time.time() < end:
            now = listed_steps(page)
            if now and now == steps and now[-1] == "HMI_START":
                break
            steps = now
            time.sleep(1.0)
        out["steps"] = steps
        if not steps or steps[-1] != "HMI_START":
            return {**out, "result": "NO_INSTRUCTIONS", "detail": "the screen did not show a full list"}
        op.settle()
        for step in steps:
            do(step, page, manual, op, out.setdefault("jogs", []))
        ends = [jog["end"] for jog in out["jogs"]]
        if fault in LIMIT_END and ends != [LIMIT_END[fault]]:
            return {**out, "result": "GAP", "detail": f"meant to jog off the {LIMIT_END[fault]} end limit, did {ends}"}
        if not wait_running(plc, op, 2):
            return {**out, "result": "GAP", "detail": f"not running again: {op.state()}"}
        out["seconds"] = round(time.time() - started, 1)
        page.get_by_text("Running", exact=True).first.wait_for(timeout=10000)
    except Exception as error:  # a row for every fault, whatever went wrong
        return {**out, "result": "GAP", "detail": f"{step}: {str(error).splitlines()[0]}"}
    if plc.read("Mon.xViolation"):
        return {**out, "result": "UNSAFE", "detail": plc.enums["E_Violation"][plc.read("Mon.nCause")]}
    if plc.read("Sim.xExposed"):
        return {**out, "result": "EXPOSED", "detail": ""}
    return {**out, "result": "OK", "detail": ""}


def wait_for(condition, what, timeout=10.0, pause=0.05):
    end = time.time() + timeout
    while not condition():
        if time.time() > end:
            raise CannotDo(f"waited {timeout:.0f} s for {what}")
        time.sleep(pause)


def stop_and_check(plc, op, page):
    """Click Stop and check the machine comes to rest in STOPPED, without an alarm, and stays there."""
    press(page, "Stop")
    wait_for(lambda: op.state() == "STOPPED", "STOPPED after the Stop button")
    where = plc.read("AxisSts.rPos")
    time.sleep(2.0)
    if op.state() != "STOPPED" or plc.read("Hmi.nFirstOut"):
        raise CannotDo(f"after Stop: state {op.state()}, alarm {plc.read('Hmi.nFirstOut')}")
    if abs(plc.read("AxisSts.rVel")) > 0.5 or abs(plc.read("AxisSts.rPos") - where) > 0.1:
        raise CannotDo("the axis still moves after Stop")
    page.get_by_text("Stopped", exact=True).first.wait_for(timeout=10000)
    return where


def run_stop(name, plc, page, manual):
    """STOP_MOVING clicks Stop while the pallet travels, STOP_IDLE while the machine is ready to start."""
    op = Operator(plc)
    out = {"fault": name}
    step = "start-up"
    try:
        plc.reset()
        time.sleep(3.0)  # OPC UA picks the PLC up again
        for step in START_UP if name == "STOP_MOVING" else START_UP[:-1]:
            do(step, page, manual, op)
        step = "Stop"
        if name == "STOP_MOVING":
            # fast, with most of the move still ahead, so the click lands before the pallet arrives
            wait_for(lambda: abs(plc.read("AxisSts.rVel")) > 200
                     and abs(plc.read("AxisCmd.rTarget") - plc.read("AxisSts.rPos")) > 500,
                     "a long move", timeout=30.0, pause=0.01)
            target = plc.read("AxisCmd.rTarget")
            out["short_by_mm"] = round(abs(target - stop_and_check(plc, op, page)), 1)
            if out["short_by_mm"] < 5:
                raise CannotDo("the move finished, so Stop was not pressed while moving")
        else:
            wait_for(lambda: op.state() == "IDLE", "IDLE")
            before = plc.read("AxisSts.rPos")
            if abs(stop_and_check(plc, op, page) - before) > 0.1:
                raise CannotDo("the axis moved when stopping from Idle")
    except Exception as error:
        return {**out, "result": "GAP", "detail": f"{step}: {str(error).splitlines()[0]}"}
    if plc.read("Mon.xViolation"):
        return {**out, "result": "UNSAFE", "detail": plc.enums["E_Violation"][plc.read("Mon.nCause")]}
    return {**out, "result": "OK", "detail": ""}


def main():
    args = argparse.ArgumentParser()
    args.add_argument("--out", default="screen.jsonl")
    args.add_argument("--only")
    args.add_argument("--shots", default=".")
    opts = args.parse_args()
    plc = TwinCatPlc(ROOT / "plc/types.st")
    with sync_playwright() as browser_driver, open(opts.out, "a", encoding="utf-8") as log:
        browser = browser_driver.chromium.launch(channel="msedge")
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        page, manual = context.new_page(), context.new_page()
        page.goto(URL + "/recovery")
        manual.goto(URL + "/manual")
        button(page, "Start").wait_for(timeout=60000)
        button(manual, "Jog toward home").wait_for(timeout=60000)
        for fault in FAULTS + ("STOP_MOVING", "STOP_IDLE"):
            if opts.only and fault != opts.only:
                continue
            row = (run_stop if fault.startswith("STOP_") else run)(fault, plc, page, manual)
            if row["result"] != "OK":
                page.screenshot(path=f"{opts.shots}/screen_{fault}.png", full_page=True)
            log.write(json.dumps(row) + "\n")
            log.flush()
            print(json.dumps(row), flush=True)
        page.screenshot(path=f"{opts.shots}/screen_last.png", full_page=True)
        browser.close()


if __name__ == "__main__":
    main()
