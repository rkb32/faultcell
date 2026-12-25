"""Split plc/*.st into TwinCAT objects (declaration + implementation). The .st files stay the only source.
The TwinCAT build uses the NC axis (plc/nc) where the PC build uses FB_SimAxis, and real ladder for FB_PanelLogic and
FB_Interlocks (ladder/ladder.py xml, imported by create.ps1) where the PC build uses structured text. FB_LadderTest
and FB_InterlockTest compare the two on the PLC.

Usage: python twincat/convert.py > objects.json
"""
import json
import re
import subprocess
import sys
from pathlib import Path

PLC = Path(__file__).resolve().parent.parent / "plc"
# TwinCAT tree item types
ENUM, STRUCT, FB, PROGRAM, GVL = 605, 606, 604, 602, 615
COMMENT = r"(?:\(\*(?:(?!\*\)).)*\*\)\s*)?"


# Published over OPC UA: 1 = read only, 3 = read and write. Sim and AxisCmd stay private.
OPCUA = {"Hmi": 3, "Di": 1, "AxisSts": 1, "Mon": 1, "RobotCmd": 1, "RobotSts": 1, "VisionCmd": 1, "VisionSts": 1,
         "Part": 1, "Light": 1}


def publish(gvl):
    for name, access in OPCUA.items():
        gvl, n = re.subn(rf"^(\s*)({name}\s*:)", rf"\1{{attribute 'OPC.UA.DA' := '1'}}\n\1"
                         rf"{{attribute 'OPC.UA.DA.Access' := '{access}'}}\n\1\2", gvl, flags=re.M)
        if n != 1:
            raise SystemExit(f"cannot publish {name}")
    return gvl


def convert(text):
    objects = []

    def take(pattern, make):
        nonlocal text
        for m in re.finditer(pattern, text, re.S):
            objects.append(make(m))
        text = re.sub(pattern, "", text, flags=re.S)

    def pou(m):
        # everything up to the last leading VAR block is the declaration
        head = re.match(COMMENT + r"(?:FUNCTION_BLOCK|PROGRAM)\s+\w+\s*"
                        r"(?:(?:\s|\(\*(?:(?!\*\)).)*\*\))*VAR\w*\b.*?END_VAR)*", m.group(0), re.S)
        body = m.group(0)[head.end():]
        body = re.sub(r"END_(FUNCTION_BLOCK|PROGRAM)\s*$", "", body)
        return {"name": m.group("name"), "kind": FB if m.group("k") == "FUNCTION_BLOCK" else PROGRAM,
                "decl": head.group(0).strip(), "impl": body.strip()}

    take(COMMENT + r"(?P<k>FUNCTION_BLOCK|PROGRAM)\s+(?P<name>\w+).*?END_(?P=k)\b", pou)
    take(COMMENT + r"TYPE\s+(?P<name>\w+)\s*:\s*STRUCT.*?END_STRUCT\s+END_TYPE",
         lambda m: {"name": m.group("name"), "kind": STRUCT, "impl": "",
                    "decl": re.sub(r"END_STRUCT\s+END_TYPE", "END_STRUCT\nEND_TYPE",
                                   re.sub(r":\s*STRUCT", ":\nSTRUCT", m.group(0))).strip()})
    take(COMMENT + r"TYPE\s+(?P<name>\w+)\s*:\s*\([^;]*?\)\s*;\s*END_TYPE",
         lambda m: {"name": m.group("name"), "kind": ENUM, "impl": "",
                    "decl": re.sub(r"\)\s*;\s*END_TYPE", ") DINT;\nEND_TYPE",
                                   re.sub(r"(?=TYPE\s+\w+\s*:)", "{attribute 'qualified_only'}\n",
                                          m.group(0), count=1)).strip()})
    take(r"VAR_GLOBAL(?P<c>\s+CONSTANT)?\b.*?END_VAR",
         lambda m: {"name": "GVL_Const" if m.group("c") else "GVL", "kind": GVL, "impl": "",
                    "decl": m.group(0).strip() if m.group("c") else publish(m.group(0).strip())})
    left = re.sub(r"\(\*.*?\*\)", "", text, flags=re.S).strip()
    if left:
        raise SystemExit(f"not converted: {left[:200]!r}")
    return objects


def main():
    found = [o for f in ("types.st", "control.st", "sim.st", "nc/nc_axis.st")
             for o in convert((PLC / f).read_text(encoding="utf-8"))]
    ladder = PLC.parent / "ladder"
    for source in ("panel.rungs", "interlock.rungs"):
        twin = subprocess.run([sys.executable, str(ladder / "ladder.py"), "twin", str(ladder / source)], check=True,
                              capture_output=True, text=True, encoding="utf-8").stdout
        found += convert(twin)
    main_pou = next(o for o in found if o["name"] == "MAIN")
    if main_pou["decl"].count("FB_SimAxis") != 1:
        raise SystemExit("MAIN no longer declares exactly one FB_SimAxis")
    main_pou["decl"] = main_pou["decl"].replace("FB_SimAxis", "FB_NcAxis")
    decl, n = re.subn(r"^(\s*)(fbPanel\s*:)", "\\1fbLadTest  : FB_LadderTest;\n\\1fbLockTest : FB_InterlockTest;\n"
                      "\\1{attribute 'OPC.UA.DA' := '1'}\n\\1{attribute 'OPC.UA.DA.Access' := '1'}\n\\1\\2", main_pou["decl"], flags=re.M)
    if n != 1:
        raise SystemExit("MAIN no longer declares exactly one fbPanel")
    main_pou["decl"], main_pou["impl"] = decl, main_pou["impl"] + "\nfbLadTest();\nfbLockTest();"
    found = [o for o in found if o["name"] != "FB_SimAxis"]
    order = [ENUM, STRUCT, GVL, FB, PROGRAM]
    json.dump(sorted(found, key=lambda o: order.index(o["kind"])), sys.stdout, indent=1)


if __name__ == "__main__":
    main()
