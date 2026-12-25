"""Writes IO_CHECKOUT.md from plc/types.st and ladder/panel.rungs, so no signal can be forgotten.

python commissioning/io_sheet.py
"""
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "ladder"))
import ladder  # noqa: E402

TYPES = HERE.parent / "plc" / "types.st"
OUT = HERE / "IO_CHECKOUT.md"
MISSING = "**DEFINE A TEST**"
# Field input: (what to do at the device, what the PLC must show)
FIELD = {
    "xEStopOk": ("Press every e-stop in turn, release it, lift one wire", "FALSE while pressed and with the wire off"),
    "xGateClosed": ("Open the gate, close it, lift one wire", "FALSE while open and with the wire off"),
    "xRelayOn": ("With e-stop and gate healthy, press and hold reset, then release", "TRUE only after the button is released"),
    "xBreakerOk": ("Switch the drive breaker off and on", "FALSE while off"),
    "xLimitPosOk": ("Drive off: operate the positive limit by hand, lift one wire", "FALSE while operated and with the wire off"),
    "xLimitNegOk": ("Drive off: operate the negative limit by hand, lift one wire", "FALSE while operated and with the wire off"),
    "xHomeSwitch": ("Drive off: operate the home switch by hand", "TRUE only while operated"),
    "xResetBtn": ("Press and release the safety reset button", "TRUE only while pressed"),
}
LINKS = (("ST_RobotCmd", "PLC", "Robot"), ("ST_RobotSts", "Robot", "PLC"),
         ("ST_VisionCmd", "PLC", "Camera"), ("ST_VisionSts", "Camera", "PLC"))
VALUES = {"BOOL": ("Set, then clear", "Follows both ways, nothing else changes"),
          "DINT": ("Send 1, 4, 0", "Same number arrives"), "LREAL": ("Send -12.5, then 0", "Same value and unit")}
LAMPS = {"xResetLamp": "Reset lamp", "xHorn": "Horn", "xRed": "Red light", "xAmber": "Amber light", "xGreen": "Green light"}
INTERNAL = {"xSafetyOk", "xAxisPermit", "xMovePermit", "xRobotPermit", "xBtnStuck"}     # used in the PLC, not wired


def structs(text):
    """{struct name: [(field, type, comment)]}"""
    found = {}
    for name, body in re.findall(r"TYPE\s+(\w+)\s*:\s*STRUCT(.*?)END_STRUCT", text, re.S):
        found[name] = [(n.strip(), t, c.strip()) for names, t, c in
                       re.findall(r"([\w ,]+?)\s*:\s*(\w+)\s*;[ \t]*(?:\(\*(.*?)\*\))?", body) for n in names.split(",")]
    return found


def sheet(types_text, outputs):
    all_structs = structs(types_text)
    number = 0

    def table(rows):
        nonlocal number
        lines = ["| No | Signal | From, to | Do | Expect | Terminal | Result | By, date |", "|---|---|---|---|---|---|---|---|"]
        for signal, path, do, expect in rows:
            number += 1
            lines.append(f"| {number} | {signal} | {path} | {do} | {expect} |  |  |  |")
        return "\n".join(lines) + "\n"

    parts = ["# I/O checkout\n\nMade by `io_sheet.py` from `plc/types.st` and `ladder/panel.rungs`. Do not edit the signal "
             "columns by hand.\nMotion power off, robot in teach mode, camera offline. Terminal numbers come from the "
             "electrical package. Nothing on this sheet has been tested on hardware.\n",
             "## Field inputs (TRUE = healthy, a broken wire must read as a fault)\n",
             table([(f"`Di.{n}`", "Field, PLC", *FIELD.get(n, (MISSING, MISSING))) for n, _, _ in all_structs["ST_Inputs"]]),
             "## Panel outputs (from the ladder block)\n",
             table([(f"`{n}`", f"PLC, {LAMPS[n].lower()}", "Force on, then off", "Only this one switches") if n in LAMPS
                    else (f"`{n}`", "PLC, ?", MISSING, MISSING) for n in outputs if n not in INTERNAL])]
    for struct, source, target in LINKS:
        if struct in all_structs:
            parts += [f"## {source} to {target}\n",
                      table([(f"`{struct[3:]}.{n}`" + (f" {c}" if c else ""), f"{source}, {target}",
                              *VALUES.get(t, (MISSING, MISSING))) for n, t, c in all_structs[struct]])]
    parts.append("Tested by: ____________  Checked by: ____________  Date: ____________\n")
    return "\n".join(parts)


def build():
    names = ladder.parse(ladder.SOURCE.read_text(encoding="utf-8"))[1]
    return sheet(TYPES.read_text(encoding="utf-8"), [n for n, _ in names["out"]])


if __name__ == "__main__":
    text = build()
    OUT.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {OUT.name}, signals without a test: {text.count(MISSING) // 2}")
