"""Builds the Ignition 8.3 tags, alarms, Perspective project and an HTML preview from the PLC source and alarms.json.

Usage: python hmi/build.py
"""
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent

# ---- settings -------------------------------------------------------------------------------------------------------
NODE = "ns=4;s={path}"            # OPC UA node id pattern. UNVERIFIED: read the real one from the TwinCAT server first
SERVER = "TwinCAT"                # name of the OPC UA connection in Ignition
PROVIDER, FOLDER = "[default]", "faultcell"
JOURNAL = "faultcell"             # name of the Internal alarm journal in the gateway, made by hand
STRUCTS = ["Hmi", "Di", "AxisSts", "Mon", "RobotCmd", "RobotSts", "VisionCmd", "VisionSts", "Part"]   # Sim, AxisCmd: private
TYPES = {"BOOL": "Boolean", "DINT": "Int4", "LREAL": "Float8"}
TRACK = (-30.0, 1000.0)           # travel limits, mm

# Operator commands: field, button text, PLC states that accept it. check.py compares this with SPEC.md and control.st
COMMANDS = {
    "xCmdClear": ("Clear", ["ABORTED"]),
    "xCmdHome": ("Home", ["STOPPED"]),
    "xCmdRobotReset": ("Robot reset", ["STOPPED"]),
    "xCmdRobotHome": ("Robot home", ["STOPPED"]),
    "xCmdReset": ("Reset", ["STOPPED"]),
    "xCmdStart": ("Start", ["IDLE"]),
    "xCmdStop": ("Stop", ["EXECUTE", "IDLE"]),
}
JOG = {"xJogNeg": ("Jog toward home", ["ABORTED", "STOPPED"]), "xJogPos": ("Jog away from home", ["ABORTED", "STOPPED"])}

STATE_TEXT = {"CLEARING": "Clearing", "STOPPED": "Stopped", "IDLE": "Ready to start", "EXECUTE": "Running",
              "STOPPING": "Stopping", "ABORTING": "Stopping on a fault", "ABORTED": "Stopped by a fault",
              "RESETTING": "Getting ready"}

# Every recovery step: text, place, and what the signals say now (None = only a person can tell). It is shown as a live
# value, never as "done": the gate is closed when a jam starts, although the operator still has to open and close it.
MACHINE, PANEL, SCREEN = "At machine", "Panel door", "This screen"
STEPS = {
    "CHECK_AREA_CLEAR": ("Check that nobody is inside the guarded area", MACHINE, None),
    "RELEASE_ESTOP": ("Turn the E-stop button to release it", MACHINE, ("Di.xEStopOk", "released", "still pressed")),
    "OPEN_GATE": ("Open the guard gate", MACHINE, None),
    "CLOSE_GATE": ("Leave the guarded area and close the gate", MACHINE, ("Di.xGateClosed", "gate closed", "gate open")),
    "LOCK_GATE": ("Hang your personal lock on the open gate", MACHINE, None),
    "UNLOCK_GATE": ("Take your lock off the gate", MACHINE, None),
    "CHECK_MOTOR": ("Keep the breaker off and lock it off before touching anything, then check the motor, cable and load. Do not reach past the guard: call maintenance", MACHINE, None),
    "RESET_BREAKER": ("Switch the motor breaker back on", PANEL, ("Di.xBreakerOk", "breaker on", "breaker off")),
    "REMOVE_JAM": ("Remove what blocks the pallet", MACHINE, None),
    "REPAIR_HOME_SWITCH": ("Clean or replace the home switch", MACHINE, None),
    "CHECK_RELAY": ("Find out why the safety relay dropped: supply, wiring, contactor feedback", PANEL, None),
    "CLEAR_ROBOT_COLLISION": ("Remove what the robot hit and check the gripper", MACHINE, None),
    "FREE_ROBOT": ("Find and remove what stopped the robot", MACHINE, None),
    "CHECK_ROBOT_POSITION": ("Check where the arm is: if it is not at home, the signal is right", MACHINE, None),
    "REPAIR_HOME_SIGNAL": ("If the arm is at home, repair its signal: output, cable, input", MACHINE, None),
    "REMOVE_DROPPED_PART": ("Take out the dropped part and check the gripper", MACHINE, None),
    "REPAIR_DRIVE": ("Breaker off and locked, check there is no voltage, repair the drive, unlock, breaker on. Do not reach in: if the axis is stuck, call maintenance", PANEL, None),
    "RESTART_CAMERA": ("Switch the camera off and on, then wait for its ready light", PANEL, ("VisionSts.xReady", "camera ready", "not ready")),
    "CLEAN_CAMERA_LENS": ("Clean the camera lens, then check the light and the labels", MACHINE, None),
    "PRESS_RELAY_RESET": ("Press and release the safety reset button", PANEL, ("Di.xRelayOn", "relay on", "relay off")),
    "JOG_OFF_LIMIT": ("Manual screen: hold the jog button that leads away from the limit", "Manual screen",
                      ("!Hmi.xLimitPos && !Hmi.xLimitNeg", "limits clear", "on a limit")),
    "HMI_CLEAR": ("Press Clear", SCREEN, ("Hmi.nFirstOut = 0", "cleared", "not cleared")),
    "HMI_HOME": ("Press Home and wait until the axis is homed", SCREEN, ("Hmi.xHomed", "homed", "not homed")),
    "HMI_ROBOT_RESET": ("Press Robot reset", SCREEN, ("RobotSts.xFault", "robot fault", "no robot fault")),
    "HMI_ROBOT_HOME": ("Press Robot home and wait until the robot is at home", SCREEN, ("Hmi.xRobotHomed", "at home", "not confirmed")),
    "HMI_RESET": ("Press Reset", SCREEN, ("Hmi.nState = 4 || Hmi.nState = 6", "ready", "not ready")),
    "HMI_START": ("Press Start", SCREEN, ("Hmi.nState = 6", "running", "not running")),
}
LAST_STEPS = ["HMI_RESET", "HMI_START"]   # the same after every fault

# The machine has already stopped when any of these appears, so none is Critical.
PRIORITY = {
    1: ("Medium", "Pressed by a person on purpose; the machine is stopped"),
    2: ("Low", "Often opened on purpose; the machine is stopped"),
    3: ("High", "Possible short circuit or overload; resetting without finding the cause can do damage"),
    4: ("Medium", "Something blocks the pallet; the drive is already off"),
    5: ("High", "Position was lost: the machine moved further than it knew"),
    6: ("Medium", "The machine cannot find its zero; it stays stopped"),
    7: ("High", "The safety circuit dropped although E-stop and gate are fine: possible fault in the safety circuit"),
    8: ("High", "The robot may have hit something"),
    9: ("Medium", "The robot stopped partway, possibly over the pallet"),
    10: ("Medium", "A loose part is lying in the machine"),
    11: ("Low", "Production waits; no danger and no damage"),
    12: ("Low", "Production waits; labels or lens need attention"),
    13: ("Medium", "The robot may be over the pallet; the axis is held"),
    14: ("Medium", "The drive does not do what it is told; the machine is stopped"),
}
VIOLATION = ("Critical", "The machine moved when it should not have. Do not run it. Call maintenance")

BLOCK_TEXT = {
    "OK": "", "SAFETY_NOT_RESET": "The safety relay is off. Press the safety reset button first",
    "FAULT_STILL_PRESENT": "The cause is still there: ", "NOT_HOMED": "The axis is not homed. Press Home first",
    "WRONG_STATE": "Not possible in this machine state", "JOG_INTO_LIMIT": "Already on that limit. Jog the other way",
    "ROBOT_FAULTED": "The robot has a fault. Press Robot reset first",
    "ROBOT_NOT_HOME": "The robot is not at home. Press Robot home first",
}
SEQ_TEXT = {"MOVE_A": "Pallet to pick position", "INSPECT": "Camera check", "PICK": "Robot picks the part",
            "PLACE": "Robot places the part", "MOVE_B": "Pallet to exit"}
RESULT_TEXT = {"NONE": "-", "GOOD": "Good", "VISION_REJECT": "Rejected by camera", "NO_READ": "Label not readable"}

# What each input means on the wire: text when TRUE, text when FALSE, is FALSE abnormal
INPUT_TEXT = {
    "xEStopOk": ("E-stop circuit", "Healthy", "Pressed or wire broken", True),
    "xGateClosed": ("Guard gate", "Closed", "Open or wire broken", True),
    "xRelayOn": ("Safety relay", "On", "Off: needs reset", True),
    "xBreakerOk": ("Motor breaker", "On", "Tripped", True),
    "xLimitPosOk": ("Limit, far end", "Clear", "Reached", True),
    "xLimitNegOk": ("Limit, home end", "Clear", "Reached", True),
    "xHomeSwitch": ("Home switch", "On", "Off", False),
    "xResetBtn": ("Reset button", "Pressed", "Released", False),
}

BG, PANEL_BG, LINE, TEXT, MUTED = "#D6D6D6", "#E8E8E8", "#9A9A9A", "#2E2E2E", "#5A5A5A"
COLOR = {"Critical": ("#B00020", "#FFFFFF"), "High": ("#C2500A", "#FFFFFF"), "Medium": ("#F2C230", "#2E2E2E"),
         "Low": ("#3F78A8", "#FFFFFF")}


# ---- PLC source -----------------------------------------------------------------------------------------------------
def read_plc(text):
    """Enums, published structs (field: type) and constants from types.st."""
    clean = re.sub(r"\(\*.*?\*\)", "", text, flags=re.S)
    enums = {m[1]: {k: int(v) for k, v in re.findall(r"(\w+)\s*:=\s*(\d+)", m[2])}
             for m in re.finditer(r"TYPE\s+(\w+)\s*:\s*\(([^;]*?)\)\s*;", clean)}
    structs = {m[1]: dict(re.findall(r"(\w+)\s*:\s*(\w+)\s*;", m[2]))
               for m in re.finditer(r"TYPE\s+(\w+)\s*:\s*STRUCT(.*?)END_STRUCT", clean, re.S)}
    globals_ = dict(re.findall(r"(\w+)\s*:\s*(ST_\w+)\s*;", clean))
    const = {k: float(v) for k, v in re.findall(r"(c\w+)\s*:\s*\w+\s*:=\s*([\d.]+)", clean)}
    tags = {name: structs[globals_[name]] for name in STRUCTS if name in globals_}
    return enums, tags, const


def panel_outputs(text):
    return dict(re.findall(r"^out\s+(\w+)\s+(.+)$", text, re.M))


# ---- expressions: written once as  Hmi.nState = 2 && !Di.xRelayOn , $name = view parameter ----------------------------
def translate(expr, tag, param, swaps):
    parts = re.split(r'("[^"]*")', expr)
    for i in range(0, len(parts), 2):
        for old, new in swaps:
            parts[i] = re.sub(old, new, parts[i])
        parts[i] = re.sub(r"\$(\w+)", param, parts[i])
        parts[i] = re.sub(r"\b([A-Z]\w+)\.([a-z]\w+)\b", tag, parts[i])
    return "".join(parts)


def ignition(expr):
    return translate(expr, rf"{{{PROVIDER}{FOLDER}/\1/\2}}", r"{view.params.\1}", [])


def javascript(expr):
    return translate(expr, r't("\1/\2")', r"p.\1",
                     [(r"(?<![<>!=])=(?!=)", "=="), (r"\bif\(", "if_("), (r"\bcase\(", "case_(")])


def choose(tag, pairs, default='"?"'):
    return f"case({tag}, " + ", ".join(f"{k}, {json.dumps(v)}" for k, v in pairs) + f", {default})"


def any_state(states, enums):
    return "(" + " || ".join(f"Hmi.nState = {enums['E_State'][s]}" for s in states) + ")"


# ---- view parts -----------------------------------------------------------------------------------------------------
class View:
    def __init__(self, name, width=1200, height=720, params=None, header=True):
        self.name, self.width, self.height, self.params, self.items = name, width, height, params or {}, []
        if header and name != "Header":
            self.add("ia.display.view", "Header", 0, 0, 1200, 90, {"path": "Header"})

    def add(self, kind, name, x, y, w, h, props=None, expr=None, events=None):
        if any(i["name"] == name for i in self.items):
            raise SystemExit(f"{self.name}: two items are called {name}")
        self.items.append({"kind": kind, "name": name, "box": [x, y, w, h], "props": props or {},
                           "expr": expr or {}, "events": events or {}})

    def label(self, name, x, y, w, h, text="", expr=None, size=16, color=TEXT, back=None, bold=False, align="left",
              border=None, pad=8, **dynamic):
        style = {"fontSize": size, "color": color, "textAlign": align, "padding": f"0 {pad}px", "overflow": "hidden"}
        if back and back.startswith("#"):
            style["backgroundColor"] = back
        elif back:   # an expression, not a colour
            dynamic["back"] = back
        if bold:
            style["fontWeight"] = "bold"
        if border:
            style["border"] = f"1px solid {border}"
        exprs = {"props.text": expr} if expr else {}
        exprs.update({{"back": "props.style.backgroundColor", "fore": "props.style.color", "show": "meta.visible",
                       "move": "position.x"}[k]: v for k, v in dynamic.items()})
        self.add("ia.display.label", name, x, y, w, h, {"text": text, "alignVertical": "center", "style": style}, exprs)

    def panel(self, name, x, y, w, h, title):
        self.label(name + "Panel", x, y, w, h, back=PANEL_BG, border=LINE)
        self.label(name + "Title", x + 8, y + 6, w - 16, 26, title, size=15, color=MUTED, bold=True)

    def command(self, field, x, y, w, h, enums):
        text, states = COMMANDS[field]
        self.add("ia.input.button", field, x, y, w, h, {"text": text, "style": BUTTON},
                 greyed(f"isGood(Hmi.nState) && {any_state(states, enums)}"),
                 {"component.onActionPerformed": f'faultcell.command("{field}")'})

    def jog(self, field, x, y, w, h, enums):
        text, states = JOG[field]
        off = f'faultcell.jog("{field}", False)'
        self.add("ia.input.button", field, x, y, w, h, {"text": text, "style": BUTTON},
                 greyed(f"isGood(Hmi.nState) && Di.xRelayOn && {any_state(states, enums)}"),
                 {"dom.onMouseDown": f'faultcell.jog("{field}", True)', "dom.onMouseUp": off, "dom.onMouseLeave": off,
                  "dom.onTouchStart": f'faultcell.jog("{field}", True)', "dom.onTouchEnd": off,
                  "dom.onTouchCancel": off, "system.onShutdown": off})


BUTTON = {"backgroundColor": "#F4F4F4", "color": TEXT, "border": "1px solid #6E6E6E", "fontSize": 18}


def greyed(usable):
    """A button that cannot be pressed must look it. The fixed colours hide Perspective's own disabled look."""
    return {"props.enabled": usable,
            "props.style.backgroundColor": f'if({usable}, "{BUTTON["backgroundColor"]}", "{PANEL_BG}")',
            "props.style.color": f'if({usable}, "{TEXT}", "#9A9A9A")',
            "props.style.border": f'if({usable}, "2px solid #333333", "1px dashed #B0B0B0")'}


def views(enums, tags, const, faults, panel):
    state = enums["E_State"]
    state_text = choose("Hmi.nState", [(state[k], v) for k, v in STATE_TEXT.items()])
    fault_text = lambda tag, none: choose(tag, [(0, none)] + [(int(k), v["name"]) for k, v in faults.items()])
    prio = lambda tag, part, none: choose(tag, [(0, none)] + [(k, COLOR[v[0]][part]) for k, v in PRIORITY.items()
                                                            if str(k) in faults], json.dumps(COLOR["High"][part]))
    result = []

    # Header, on every screen
    v = View("Header", 1200, 90)
    v.label("Bar", 0, 0, 1200, 90, back="#C4C4C4", border=LINE)
    v.label("Cell", 12, 6, 200, 36, "faultcell", size=20, bold=True)
    v.label("State", 220, 6, 260, 36, expr=state_text, size=20, bold=True)
    v.label("Alarm", 490, 6, 698, 36, expr=fault_text("Hmi.nFirstOut", "No fault"), size=18, bold=True,
            back=prio("Hmi.nFirstOut", 0, "#C4C4C4"), fore=prio("Hmi.nFirstOut", 1, MUTED))
    v.label("LinkLost", 490, 6, 698, 36, "No data from the PLC. The values on this screen are old", size=18, bold=True,
            back=COLOR["High"][0], color=COLOR["High"][1], show="!isGood(Hmi.nState)")
    for i, (text, url) in enumerate(PAGES):
        v.add("ia.navigation.link", "Go" + text.split()[0], 12 + i * 172, 50, 166, 32,
              {"text": text, "url": url, "style": {"fontSize": 16, "color": TEXT, "padding": "4px 8px"}})
    result.append(v)

    # Overview
    v = View("Overview")
    v.panel("Machine", 24, 106, 566, 96, "Machine")
    v.label("StateBig", 32, 136, 550, 56, expr=state_text, size=32, bold=True)
    v.panel("Work", 610, 106, 566, 96, "Current step")
    if "nSeq" in tags["Hmi"] and "E_Seq" in enums:
        v.label("Step", 618, 136, 550, 56, size=24, expr=f"if(Hmi.nState = {state['EXECUTE']}, "
                + choose("Hmi.nSeq", [(enums["E_Seq"][k], t) for k, t in SEQ_TEXT.items() if k in enums["E_Seq"]])
                + ', "-")')
    v.panel("Axis", 24, 216, 1152, 170, "Pallet position")
    left, width, (low, high) = 80, 1040, TRACK
    at = lambda mm: round(left + (mm - low) / (high - low) * width)
    v.label("Position", 900, 222, 268, 30, expr='numberFormat(AxisSts.rPos, "0.0") + " mm"', size=20, bold=True,
            align="right")
    v.label("Track", left, 306, width, 8, back="#8C8C8C", pad=0)
    for name, mm, text in (("LimitLow", low, "Limit"), ("Zero", 0, "Home"), ("PosA", const["cPosA"], "Pick"),
                           ("PosB", const["cPosB"], "Exit"), ("LimitHigh", high, "Limit")):
        v.label(name + "Tick", at(mm) - 1, 296, 3, 28, back=MUTED, pad=0)
        side = "right" if name in ("LimitLow", "PosB") else "left" if name in ("Zero", "LimitHigh") else "center"
        x = {"right": at(mm) - 56, "left": at(mm) - 4, "center": at(mm) - 35}[side]
        v.label(name + "Text", x, 326, 70 if side == "center" else 60, 40, text, size=14, color=MUTED, align=side)
    v.label("Pallet", at(0), 274, 56, 26, "", back="#5C5C5C",
            move=f"{left - 28} + (max({low}, min({high}, AxisSts.rPos)) - ({low})) * {width} / {high - low}")
    limit = "Hmi.xLimitPos || Hmi.xLimitNeg"
    v.label("LimitNote", 300, 222, 560, 30, "On a travel limit", size=16, bold=True, back=COLOR["High"][0],
            color=COLOR["High"][1], align="center", show=limit)
    v.panel("Robot", 24, 400, 372, 200, "Robot")
    if "RobotSts" in tags:
        v.label("RobotState", 32, 434, 356, 44, size=22, bold=True,
                expr='if(RobotSts.xFault, "Fault", if(!RobotSts.xReady, "Not enabled", if(RobotSts.xRunning, "Moving", '
                     'if(RobotSts.xAtHome, "At home", "Stopped away from home"))))',
                back=f'if(RobotSts.xFault, "{COLOR["High"][0]}", "{PANEL_BG}")',
                fore=f'if(RobotSts.xFault, "{COLOR["High"][1]}", "{TEXT}")')
        v.label("RobotPart", 32, 484, 356, 30, expr='if(RobotSts.xGripOk, "Holding a part", "Gripper empty")')
        v.label("RobotProg", 32, 514, 356, 30, expr='"Program " + RobotSts.nProgramEcho')
        v.label("RobotHomed", 32, 544, 356, 30, expr='if(Hmi.xRobotHomed, "Home position confirmed", "Must be sent home")')
    v.panel("Camera", 414, 400, 372, 200, "Camera")
    if "VisionSts" in tags:
        v.label("CameraState", 422, 434, 356, 44, size=22, bold=True,
                expr='if(VisionSts.nError != 0, "Error " + VisionSts.nError, if(VisionSts.xBusy, "Looking", '
                     'if(VisionSts.xReady, "Ready", "Not ready")))')
        v.label("CameraCode", 422, 484, 356, 30, expr='"Last label: " + if(Part.nCode = 0, "not read", "" + Part.nCode)'
                if "Part" in tags else None)
        v.label("CameraResult", 422, 514, 356, 30, expr='"Last part: " + ' + choose(
            "Part.nResult", [(enums["E_PartResult"][k], t) for k, t in RESULT_TEXT.items()]) if "Part" in tags else None)
    v.panel("Light", 804, 400, 372, 200, "Stack light and permits")
    for i, (lamp, on, off) in enumerate((("xRed", "#D0021B", "#8F7F80"), ("xAmber", "#F5A623", "#96907F"),
                                         ("xGreen", "#2E9E44", "#7F8C81"))):
        v.label("Lamp" + lamp[1:], 820, 440 + i * 48, 64, 42, border=MUTED, back=f'if(Panel.{lamp}, "{on}", "{off}")')
        v.label("LampText" + lamp[1:], 890, 440 + i * 48, 90, 42, expr=f'if(Panel.{lamp}, "on", "off")', color=MUTED)
    for i, (name, text) in enumerate((("xAxisPermit", "Drive power"), ("xMovePermit", "Pallet may move"),
                                      ("xRobotPermit", "Robot may enter"), ("xHorn", "Horn"))):
        if name in panel:
            v.label("Permit" + name[1:], 980, 440 + i * 36, 188, 32, size=15,
                    expr=f'"{text}: " + if(Panel.{name}, "yes", "no")')
    for i, field in enumerate(("xCmdStart", "xCmdStop")):
        v.command(field, 24 + i * 200, 624, 184, 64, enums)
    if "nGood" in tags["Hmi"]:
        v.label("Counts", 440, 624, 736, 64, size=20, align="right",
                expr='"Good " + Hmi.nGood + " | Rejected " + Hmi.nReject + " | Not readable " + Hmi.nNoRead')
    result.append(v)

    # One row of the recovery list
    v = View("Step", 758, 31, {"nr": 1, "code": "", "text": "", "place": ""}, header=False)
    now = "case($code, " + ", ".join(f'"{c}", if({s[2][0]}, "{s[2][1]}", "{s[2][2]}")' for c, s in STEPS.items() if s[2]) + ', "")'
    v.label("Nr", 0, 0, 40, 29, expr='"" + $nr', size=16, bold=True, align="right")
    v.label("Text", 44, 0, 494, 29, expr="$text", size=14)
    v.label("Place", 540, 0, 104, 29, expr="$place", size=13, color=MUTED)
    v.label("Now", 644, 0, 112, 29, expr=now, size=13, bold=True, color=MUTED)
    result.append(v)

    # Alarm and recovery
    v = View("Recovery")
    v.label("Fault", 24, 106, 760, 56, size=24, bold=True, expr=fault_text("Recovery.nFault", "No fault to recover from"),
            back=prio("Recovery.nFault", 0, PANEL_BG), fore=prio("Recovery.nFault", 1, TEXT))
    v.label("Priority", 24, 164, 760, 26, size=15, color=MUTED, expr=choose("Recovery.nFault", [(0, "")] + [
        (k, f"Priority: {p}") for k, (p, _) in PRIORITY.items() if str(k) in faults], '""')
        + ' + if(Recovery.nFault != 0 && Hmi.nFirstOut = 0, " | Fault cleared. Finish the remaining steps", "")')
    v.add("ia.display.flex-repeater", "Steps", 24, 194, 760, 440,
          {"path": "Step", "direction": "column", "useDefaultViewWidth": True, "useDefaultViewHeight": True,
           "instances": [], "style": {"backgroundColor": PANEL_BG, "border": f"1px solid {LINE}"}},
          {"steps": "Recovery.nFault * 2 + if(Recovery.xHomeNeeded, 1, 0)"})
    v.label("Lockout", 24, 640, 760, 44, "Before reaching into the machine, follow the site lockout procedure. "
            "The safety reset button on the panel is never pressed by this screen.", size=14, color=MUTED)
    v.panel("Last", 808, 106, 368, 128, "Last command")
    ok = enums["E_Block"]
    reason = choose("Hmi.nBlock", [(n, BLOCK_TEXT[k]) for k, n in ok.items()])
    v.label("Refused", 816, 138, 352, 88, size=16, expr=f'if(Hmi.nBlock = 0, "Nothing refused", {reason} + '
            f'if(Hmi.nBlock = {ok["FAULT_STILL_PRESENT"]}, {fault_text("Hmi.nBlockFault", "")}, ""))')
    v.items[-1]["props"]["style"]["whiteSpace"] = "normal"
    present = [c for c in COMMANDS if c in tags["Hmi"]]
    for i, field in enumerate(present):
        v.command(field, 808 + (i % 2) * 188, 250 + i // 2 * 78, 180, 66, enums)
    v.label("Homed", 808, 566, 368, 30, expr='"Axis: " + if(Hmi.xHoming, "homing", if(Hmi.xHomed, "homed", "not homed"))')
    if "xRobotHomed" in tags["Hmi"]:
        v.label("RobotHomed", 808, 596, 368, 30,
                expr='"Robot: " + if(Hmi.xRobotHoming, "going home", if(Hmi.xRobotHomed, "at home", "not confirmed"))')
    v.label("Relay", 808, 626, 368, 30, expr='"Safety relay: " + if(Di.xRelayOn, "on", "off")')
    result.append(v)

    # Diagnostics: every published signal
    v = View("Diagnostics", 1200, 900)
    v.panel("Inputs", 24, 106, 560, 44 + 34 * len(tags["Di"]), "Inputs, as wired. A broken wire reads as a fault")
    for i, field in enumerate(tags["Di"]):
        name, on, off, bad = INPUT_TEXT.get(field, (field, "On", "Off", False))
        y = 140 + i * 34
        v.label("InName" + field, 32, y, 240, 30, name)
        colors = {"back": f'if(Di.{field}, "{PANEL_BG}", "{COLOR["Medium"][0]}")'} if bad else {}
        v.label("InValue" + field, 280, y, 220, 30, expr=f'if(Di.{field}, "{on}", "{off}")', **colors)
        v.label("InTag" + field, 504, y, 76, 30, field[1:], size=11, color=MUTED)
    y, x = 160 + 34 * len(tags["Di"]), 24
    columns = {24: y, 610: 106}
    for struct in [s for s in STRUCTS if s in tags and s not in ("Hmi", "Di")]:
        x = min(columns, key=columns.get)
        top, fields = columns[x], tags[struct]
        height = 38 + 24 * ((len(fields) + 1) // 2)
        v.panel(struct, x, top, 566 if x > 24 else 560, height, SIGNAL_GROUPS[struct])
        for i, (field, type_) in enumerate(fields.items()):
            shown = {"BOOL": f'if({struct}.{field}, "on", "off")', "LREAL": f'numberFormat({struct}.{field}, "0.0")',
                     "DINT": f'"" + {struct}.{field}'}[type_]
            v.label(struct + field, x + 8 + i % 2 * 276, top + 32 + i // 2 * 24, 272, 24, size=14,
                    expr=f'"{field[1:]}: " + {shown}',
                    **({"back": f'if({struct}.{field}, "{COLOR["Critical"][0]}", "{PANEL_BG}")',
                        "fore": f'if({struct}.{field}, "{COLOR["Critical"][1]}", "{TEXT}")'}
                       if field in ("xViolation", "xFault") else {}))
        columns[x] = top + height + 12
    v.height = max(columns.values()) + 10
    result.append(v)

    # Production
    v = View("Production")
    if "Part" in tags:
        total = "(Hmi.nGood + Hmi.nReject + Hmi.nNoRead)"
        for i, (name, text, expr) in enumerate((("Good", "Good parts", '"" + Hmi.nGood'),
                                                ("Reject", "Rejected by camera", '"" + Hmi.nReject'),
                                                ("NoRead", "Label not readable", '"" + Hmi.nNoRead'),
                                                ("Yield", "First-pass yield", f'if({total} = 0, "-", '
                                                 f'numberFormat(Hmi.nGood * 100.0 / max(1, {total}), "0.0") + " %")'))):
            v.panel(name, 24 + i * 292, 106, 276, 130, text)
            v.label(name + "Value", 32 + i * 292, 146, 260, 76, expr=expr, size=40, bold=True)
        v.panel("LastPart", 24, 256, 568, 220, "Last part")
        for i, (text, expr) in enumerate((
                ("Serial", '"" + Part.nSerial'), ("Label", 'if(Part.nCode = 0, "not read", "" + Part.nCode)'),
                ("Result", choose("Part.nResult", [(enums["E_PartResult"][k], t) for k, t in RESULT_TEXT.items()])),
                ("Cycle time", 'numberFormat(Part.rCycle, "0.00") + " s"'))):
            v.label("PartName%d" % i, 32, 294 + i * 42, 160, 38, text, color=MUTED)
            v.label("PartValue%d" % i, 200, 294 + i * 42, 380, 38, expr=expr, size=20)
    v.panel("Moves", 608, 256, 568, 220, "Pallet moves since power-up")
    v.label("MovesValue", 616, 296, 550, 80, expr='"" + Hmi.nMoves', size=40, bold=True)
    result.append(v)

    # Manual
    v = View("Manual")
    v.panel("Jog", 24, 106, 760, 330, "Jog. The pallet moves only while a button is held")
    v.label("JogPos", 32, 140, 740, 50, expr='numberFormat(AxisSts.rPos, "0.0") + " mm"', size=32, bold=True)
    for i, (field, lamp, text) in enumerate((("xJogNeg", "xLimitNeg", "Limit, home end"), ("xJogPos", "xLimitPos", "Limit, far end"))):
        v.jog(field, 48 + i * 370, 210, 340, 110, enums)
        v.label("Lamp" + lamp, 48 + i * 370, 332, 340, 40, align="center", border=LINE,
                expr=f'"{text}: " + if(Hmi.{lamp}, "reached", "clear")',
                back=f'if(Hmi.{lamp}, "{COLOR["High"][0]}", "{PANEL_BG}")', fore=f'if(Hmi.{lamp}, "{COLOR["High"][1]}", "{TEXT}")')
    v.label("JogNote", 32, 384, 740, 44, "Stand where you can see the pallet. Speed is limited to "
            f"{const['cVelJog']:.0f} mm/s by the PLC.", size=14, color=MUTED)
    v.panel("Refs", 808, 106, 368, 330, "Reference moves")
    for i, field in enumerate([c for c in ("xCmdHome", "xCmdRobotReset", "xCmdRobotHome") if c in tags["Hmi"]]):
        v.command(field, 828, 146 + i * 84, 328, 70, enums)
    v.label("ManualReason", 24, 452, 1152, 44, size=16,
            expr=f'if(Hmi.nBlock = 0, "", "Refused: " + {reason})')
    result.append(v)
    return result


PAGES = [("Overview", "/"), ("Alarm and recovery", "/recovery"), ("Diagnostics", "/diagnostics"),
         ("Production", "/production"), ("Manual", "/manual")]
PAGE_VIEW = {"/": "Overview", "/recovery": "Recovery", "/diagnostics": "Diagnostics", "/production": "Production",
             "/manual": "Manual"}
SIGNAL_GROUPS = {"AxisSts": "Servo axis", "Mon": "Unexpected-motion monitor", "RobotCmd": "PLC to robot",
                 "RobotSts": "Robot to PLC", "VisionCmd": "PLC to camera", "VisionSts": "Camera to PLC", "Part": "Last part"}


# ---- output: tags ---------------------------------------------------------------------------------------------------
def recovery_alarm(fault_name):
    return "Recovery " + fault_name.replace(":", " -")


def make_tags(tags, faults, panel, enums):
    def opc(name, type_, path, note=None, write=False):
        tag = {"name": name, "tagType": "AtomicTag", "valueSource": "opc", "dataType": TYPES[type_],
               "opcServer": SERVER, "opcItemPath": NODE.format(path=path), "readOnly": not write}
        if note:
            tag["documentation"] = note
        return tag

    def alarm(name, value, priority, reason, **more):
        return {"name": name, "enabled": True, "mode": "Equality", "setpointA": value, "priority": priority,
                "displayPath": f"faultcell/{name}", "priorityReason": reason, **more}

    folders = []
    for struct, fields in tags.items():
        rows = [opc(f, t, f"GVL.{struct}.{f}", write=struct == "Hmi" and (f in COMMANDS or f in JOG or f == "nJogBeat"))
                for f, t in fields.items()]
        folders.append({"name": struct, "tagType": "Folder", "tags": rows})
    folders.append({"name": "Panel", "tagType": "Folder",
                    "tags": [opc(n, "BOOL", f"MAIN.fbPanel.{n}", note) for n, note in panel.items()]})
    folders.append({"name": "Recovery", "tagType": "Folder", "tags": [
        {"name": "nFault", "tagType": "AtomicTag", "valueSource": "memory", "dataType": "Int4", "value": 0,
         "documentation": "Fault being recovered from. Stays after Clear, until the machine runs again"},
        {"name": "xHomeNeeded", "tagType": "AtomicTag", "valueSource": "memory", "dataType": "Boolean", "value": False,
         "documentation": "The axis lost its position during this recovery. Stays until the machine runs again"}]})
    find = {f["name"] + "/" + t["name"]: t for f in folders for t in f["tags"]}
    find["Hmi/nFirstOut"]["alarms"] = [
        alarm(f["name"], int(k), *PRIORITY[int(k)], recoverySteps=",".join(f["steps"])) for k, f in faults.items()]
    find["Mon/xViolation"]["alarms"] = [alarm("Unexpected motion", 1, *VIOLATION)]
    # These run from the fault until the machine runs again, so active-to-clear in the journal is the recovery time.
    # No colon in the name: it separates the parts of a source path
    find["Recovery/nFault"]["alarms"] = [
        {"name": recovery_alarm(f["name"]), "enabled": True, "mode": "Equality", "setpointA": int(k), "priority": "Low",
         "displayPath": f"faultcell/recovery/{f['name'].replace(':', ' -')}"} for k, f in faults.items()]
    # Clear also clears nFirstOut, but steps such as Home are still open then: keep the fault until the machine runs
    keep = "[~]" + FOLDER + "/Recovery/nFault"
    find["Hmi/nFirstOut"]["eventScripts"] = [{"eventid": "valueChanged", "script":
        f'\tif currentValue.value:\n\t\tsystem.tag.writeAsync(["{keep}"], [currentValue.value])'}]
    need = "[~]" + FOLDER + "/Recovery/xHomeNeeded"
    find["Hmi/nState"]["eventScripts"] = [{"eventid": "valueChanged", "script":
        f'\tif currentValue.value == {enums["E_State"]["EXECUTE"]}:\n'
        f'\t\tsystem.tag.writeAsync(["{keep}", "{need}"], [0, False])'}]
    # Both ways round: the fault can show before or after the axis reports its position lost
    homed, first = "[~]" + FOLDER + "/Hmi/xHomed", "[~]" + FOLDER + "/Hmi/nFirstOut"
    # (nFirstOut is looked at too, in case the copy in Recovery/nFault has not been written yet)
    find["Hmi/xHomed"]["eventScripts"] = [{"eventid": "valueChanged", "script":
        f'\tif not currentValue.value and any(v.value for v in system.tag.readBlocking(["{keep}", "{first}"])):\n'
        f'\t\tsystem.tag.writeAsync(["{need}"], [True])'}]
    find["Hmi/nFirstOut"]["eventScripts"][0]["script"] += (
        f'\n\t\tif not system.tag.readBlocking(["{homed}"])[0].value:\n\t\t\tsystem.tag.writeAsync(["{need}"], [True])')
    return {"name": FOLDER, "tagType": "Folder", "tags": folders}


# ---- output: Perspective project --------------------------------------------------------------------------------------
LIBRARY = '''"""Generated by hmi/build.py. Shared by all screens."""
ROOT = {root}
COMMANDS = {commands}
JOG = {jog}
STEP_TEXT = {steps}
LAST_STEPS = {last}
JOURNAL = {journal}


def recovery_times(hours=8):
	"""Recoveries in the alarm journal, oldest first: from the fault until the machine ran again.

	seconds is None while the machine is not running again. A recovery that began before the window is left out.
	Script console: for r in faultcell.recovery_times(): print(r)
	"""
	end = system.date.now()
	events = system.alarm.queryJournal(startDate=system.date.addHours(end, -hours), endDate=end, journalName=JOURNAL,
		source=["*" + ROOT.split("]")[1] + "Recovery/nFault*"], includeData=True)
	found = dict()  # event id -> [alarm name, active ms, clear ms]: going active and clearing are separate rows
	for event in events:
		row = found.setdefault(str(event.getId()), [event.getName(), None, None])
		for i, data in ((1, event.getActiveData()), (2, event.getClearedData())):
			if data is not None and data.getTimestamp():
				row[i] = data.getTimestamp()
	return [dict(alarm=name, started=system.date.fromMillis(began),
			seconds=None if ended is None else round((ended - began) / 1000.0, 1))
		for name, began, ended in sorted(found.values(), key=lambda r: r[1] or 0) if began is not None]


def steps(fault, homeNeeded=False):
	"""Rows for the recovery list. The steps come from the alarm itself, the wording from the step code."""
	if not fault:
		return []
	config = system.tag.getConfiguration(ROOT + "Hmi/nFirstOut", False)[0]
	for alarm in config.get("alarms", []):
		if int(float(alarm["setpointA"])) == int(fault):
			codes = str(alarm["recoverySteps"]).split(",")
			# An alarm can strike while the axis is not homed. Reset would be refused, so say what to press.
			# Its own list homes the axis otherwise, and then the robot is already home at this point.
			if "HMI_HOME" not in codes and homeNeeded:
				codes.append("HMI_HOME")
			codes += LAST_STEPS
			return [dict(nr=i + 1, code=c, text=STEP_TEXT[c][0], place=STEP_TEXT[c][1]) for i, c in enumerate(codes)]
	return [dict(nr=1, code="", text="No instructions are stored for fault %s. Call maintenance" % fault, place="")]


def command(name):
	"""Presses a command. The PLC clears the bit and decides whether to accept it."""
	if name not in COMMANDS:
		raise ValueError("not a command: %s" % name)
	system.tag.writeBlocking([ROOT + "Hmi/" + name], [True])


def jog(name, on):
	if name not in JOG:
		raise ValueError("not a jog bit: %s" % name)
	system.tag.writeBlocking([ROOT + "Hmi/" + name], [bool(on)])
	if on:
		system.util.invokeAsynchronous(beat, [name])


def beat(name):
	"""Sign of life for hold-to-run: the PLC stops the jog when nJogBeat stops changing or after its own time limit."""
	from time import sleep
	count = ROOT + "Hmi/nJogBeat"
	start = system.tag.readBlocking([count])[0].value
	for i in range(40):
		# For the first second the tag may still show the old False from before the press
		if i > 6 and not system.tag.readBlocking([ROOT + "Hmi/" + name])[0].value:
			return
		system.tag.writeBlocking([count], [start + i + 1])  # our own count: a read back could be stale too
		sleep(0.15)
'''


def component(item):
    x, y, w, h = item["box"]
    out = {"type": item["kind"], "meta": {"name": item["name"]}, "props": item["props"],
           "position": {"x": x, "y": y, "width": w, "height": h}}
    config = {}
    for prop, expr in item["expr"].items():
        if prop == "steps":   # the list is built by the script library from the alarm configuration
            # "fault * 2 + 1 if Home is needed": one number, so either change builds the list again
            config["props.instances"] = {"binding": {
                "type": "expr", "config": {"expression": ignition(expr)},
                "transforms": [{"type": "script", "code": "\treturn faultcell.steps(value // 2, value % 2 == 1)"}]}}
        else:
            config[prop] = {"binding": {"type": "expr", "config": {"expression": ignition(expr)}}}
    if config:
        out["propConfig"] = config
    for event, script in item["events"].items():
        group, name = event.split(".")
        out.setdefault("events", {}).setdefault(group, {})[name] = {
            "type": "script", "scope": "G", "config": {"script": "\t" + script}}
    return out


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    text = data if isinstance(data, str) else json.dumps(data, indent=2) + "\n"
    path.write_text(text, encoding="utf-8", newline="\n")


def resource(folder, name, data, scope="G", **attributes):
    write(folder / name, data)
    write(folder / "resource.json", {
        "scope": scope, "version": 1, "restricted": False, "overridable": True, "files": [name],
        "attributes": {"lastModification": {"actor": "hmi/build.py", "timestamp": "2026-12-24T00:00:00Z"}, **attributes}})


def make_project(folder, screens, tags):
    write(folder / "project.json", {"title": "faultcell", "description": "Servo transfer cell with recovery instructions",
                                    "parent": "", "enabled": True, "inheritable": False})
    base = folder / "com.inductiveautomation.perspective"
    for v in screens:
        view = {"custom": {}, "params": v.params, "props": {"defaultSize": {"width": v.width, "height": v.height}},
                "root": {"type": "ia.container.coord", "meta": {"name": "root"},
                         "props": {"style": {"backgroundColor": PANEL_BG if v.name == "Step" else BG}},
                         "children": [component(i) for i in v.items]}}
        if v.params:
            view["propConfig"] = {f"params.{p}": {"paramDirection": "input", "persistent": True} for p in v.params}
        resource(base / "views" / v.name, "view.json", view)
    resource(base / "page-config", "config.json",
             {"pages": {url: {"title": title, "viewPath": PAGE_VIEW[url]} for title, url in PAGES}})
    resource(base / "session-props", "props.json", {"custom": {}, "propConfig": {}, "props": {}})
    literal = lambda value: json.dumps(value, indent=1).replace("\n", "\n\t") if isinstance(value, dict) else json.dumps(value)
    resource(folder / "ignition" / "script-python" / "faultcell", "code.py", LIBRARY.format(
        root=json.dumps(f"{PROVIDER}{FOLDER}/"), commands=literal([c for c in COMMANDS if c in tags["Hmi"]]),
        jog=literal(list(JOG)), steps=literal({c: [s[0], s[1]] for c, s in STEPS.items()}), last=literal(LAST_STEPS),
        journal=json.dumps(JOURNAL)),
        scope="A", hintScope=2)


# ---- output: preview --------------------------------------------------------------------------------------------------
def make_preview(screens, tagtree, tags, enums):
    alarms = next(t for f in tagtree["tags"] if f["name"] == "Hmi" for t in f["tags"] if t["name"] == "nFirstOut")["alarms"]
    data = {
        "views": {v.name: {"w": v.width, "h": v.height, "back": PANEL_BG if v.name == "Step" else BG, "items": [
            {**i, "expr": {k: javascript(e) for k, e in i["expr"].items()}} for i in v.items]} for v in screens},
        "pages": PAGE_VIEW, "alarms": alarms, "steps": {c: [s[0], s[1]] for c, s in STEPS.items()}, "last": LAST_STEPS,
        "states": enums["E_State"], "blocks": enums["E_Block"],
        "zero": {f"{s}/{f}": (False if t == "BOOL" else 0) for s, fs in tags.items() for f, t in fs.items()},
        "panel": [t["name"] for f in tagtree["tags"] if f["name"] == "Panel" for t in f["tags"]]}
    page = (HERE / "preview_template.html").read_text(encoding="utf-8")
    write(HERE / "preview.html", page.replace("/*DATA*/null", json.dumps(data)))


def priority_table(faults):
    rows = [f"| {k} | {f['name']} | {PRIORITY[int(k)][0]} | {PRIORITY[int(k)][1]} |" for k, f in faults.items()]
    return "\n".join(["| ID | Alarm | Priority | Why |", "|---|---|---|---|"] + rows
                     + [f"| - | Unexpected motion | {VIOLATION[0]} | {VIOLATION[1]} |"])


def load():
    enums, tags, const = read_plc((ROOT / "plc" / "types.st").read_text(encoding="utf-8"))
    faults = json.loads((ROOT / "alarms.json").read_text(encoding="utf-8"))
    panel = panel_outputs((ROOT / "ladder" / "panel.rungs").read_text(encoding="utf-8"))
    missing = ({s for f in faults.values() for s in f["steps"]} - set(STEPS)
               | {k for k in faults if int(k) not in PRIORITY} | set(enums["E_Block"]) - set(BLOCK_TEXT)
               | set(enums["E_State"]) - set(STATE_TEXT))
    if missing:
        raise SystemExit(f"no text or priority written for: {sorted(missing)}")
    return enums, tags, const, faults, panel


def main():
    enums, tags, const, faults, panel = load()
    screens = views(enums, tags, const, faults, panel)
    tagtree = make_tags(tags, faults, panel, enums)
    write(HERE / "tags.json", tagtree)
    make_project(HERE / "project", screens, tags)
    make_preview(screens, tagtree, tags, enums)
    readme = HERE / "README.md"
    if readme.exists():
        text = readme.read_text(encoding="utf-8")
        new = re.sub(r"(<!-- priorities -->).*?(<!-- end -->)",
                     lambda m: f"{m[1]}\n{priority_table(faults)}\n{m[2]}", text, flags=re.S)
        write(readme, new)
    print(f"{sum(len(f['tags']) for f in tagtree['tags'])} tags, {len(faults)} fault alarms, {len(screens)} views")


if __name__ == "__main__":
    main()
