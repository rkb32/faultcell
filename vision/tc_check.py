"""Camera server, bridge and TwinCAT PLC together: do the PLC's part records match what was under the camera?

Usage (on the TwinCAT machine): python -m vision.tc_check
"""
import json
import subprocess
import sys
import time
from pathlib import Path

from vision.server import CameraServer, build

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "drill"))
from drill import START_UP, Operator      # noqa: E402
from tc_drill import TwinCatPlc           # noqa: E402

PORT = 5300


def wait(condition, timeout=40.0):
    end = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > end:
            return False
        time.sleep(0.02)
    return True


def main():
    core = build(inspect_timeout=10.0)[0]
    CameraServer(core, port=PORT).start()

    def say(line):
        reply = core.handle(line)
        assert reply.startswith("200"), (line, reply)

    say("ONLINE 1")
    say("SIM NEST 3 6")
    plc = TwinCatPlc(ROOT / "plc/types.st")
    plc.reset()
    bridge = subprocess.Popen([sys.executable, "-m", "vision.bridge", "--port", str(PORT)], cwd=ROOT)
    bad = 0
    try:
        assert wait(lambda: plc.read("VisionSts.xReady")), "bridge never reported the camera ready"
        op = Operator(plc)
        for step in START_UP:
            op.do(step)

        def part(command, expected):
            nonlocal bad
            say(command)
            serial = plc.read("Part.nSerial")
            if not wait(lambda: plc.read("Part.nSerial") != serial):
                print(command, "no part finished, alarm", plc.read("Hmi.nFirstOut"))
                bad += 1
                return
            result = plc.enums["E_PartResult"][plc.read("Part.nResult")]
            same = plc.read("Part.nCode") == core.source.truth.code
            ok = result == expected and same
            bad += not ok
            print(f"{command:26} expected {expected:13} got {result:13} code matches {same} {'OK' if ok else 'FAIL'}")

        for i, kind in enumerate(["good", "good", "missing_hole", "good", "hole_size", "missing_notch", "good"]):
            part(f"SIM {kind} {100 + i}", "GOOD" if kind == "good" else "VISION_REJECT")
        say("SIM good 300")
        for x, y, a in ((4.9, 0, 0), (5.1, 0, 0), (0, -4.9, 0), (0, -5.1, 0), (0, 0, 9.5), (0, 0, 10.5)):
            inside = abs(x) <= 5 and abs(y) <= 5 and abs(a) <= 10
            part(f"SIM AT {x} {y} {a}", "GOOD" if inside else "VISION_REJECT")
        bridge.kill()
        stopped = wait(lambda: plc.read("Hmi.nFirstOut") != 0)
        alarm = plc.enums["E_Fault"][plc.read("Hmi.nFirstOut")]
        bad += alarm != "VISION_TIMEOUT"
        print(f"bridge killed: stopped {stopped}, alarm {alarm}")
    finally:
        bridge.kill()
        plc.reset()     # hands the camera signals back to the simulation
    print("PASS" if not bad else f"FAIL ({bad})")


if __name__ == "__main__":
    main()
