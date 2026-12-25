"""Print one normal run: python3 trace.py [cell.so] [seconds]. For looking at the machine, not a test."""
import os
import sys

from drill import ROOT, START_UP, STD, TOOLS, Operator
from plc import LocalPlc


def main():
    if "LD_LIBRARY_PATH" not in os.environ:  # the loader reads it only at process start
        os.environ["LD_LIBRARY_PATH"] = str(STD)
        os.execv(sys.executable, [sys.executable, *sys.argv])
    so = sys.argv[1] if len(sys.argv) > 1 else TOOLS / "cell.so"
    seconds = float(sys.argv[2]) if len(sys.argv) > 2 else 20.0
    plc = LocalPlc(so, ROOT / "plc/types.st")
    op = Operator(plc)
    for step in START_UP:
        op.do(step)
    start, old = plc.time, None
    while plc.time - start < seconds:
        plc.run(0.01)
        now = (op.state(), plc.enums["E_Seq"][plc.read("Hmi.nSeq")], plc.read("Hmi.nMoves"),
               plc.read("RobotSts.nProgramEcho"), plc.read("RobotSts.xRunning"), plc.read("RobotSts.xGripOk"),
               plc.read("Part.nSerial"), plc.read("Part.nResult"))
        if now != old:
            print(f"{plc.time - start:6.2f}s {now[0]:8} {now[1]:8} moves={now[2]} robot={now[3]} running={now[4]:d} "
                  f"grip={now[5]:d} parts={now[6]} result={now[7]} axis={plc.read('AxisSts.rPos'):6.1f} "
                  f"cycle={plc.read('Part.rCycle'):.2f}")
        old = now
    print("alarm", plc.read("Hmi.nFirstOut"), "violation", plc.read("Mon.xViolation"))


if __name__ == "__main__":
    main()
