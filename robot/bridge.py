"""Moves the handshake between the PLC and a robot outside it: RobotCmd out, RobotSts back.

Usage (on the TwinCAT machine): python -m robot.bridge --backend fake|robodk
The status goes into RobotSts in one write, with a counter. If the bridge stops, the counter stops and after 0.5 s the
PLC faults the robot and no longer believes it is at home (FB_RobotLink). Restart the bridge to carry on.
The safety relay and the drill's robot faults (Sim.*) are read from the PLC, because no real robot is wired to them.
"""
import argparse
import sys
import time
from pathlib import Path

from robot.controller import Controller

# Field order of ST_RobotSts in plc/types.st. BOOLs come first, so no padding is needed before the DINTs
STRUCT = ("xReady", "xRunning", "xFault", "xAtHome", "xDone", "xGripOk", "xMoving", "xAway", "nProgramEcho", "nBeat")
COMMANDS = ("xEnable", "xHold", "xFaultReset", "xStart", "nProgram")


class Bridge:
    """`plc` needs read(tag), write(tag, value) and write_struct(group, values)."""

    def __init__(self, plc, arm):
        self.plc, self.controller, self.beat = plc, Controller(arm), 0
        self.step(0.0)

    def step(self, dt):
        read = self.plc.read
        cmd = {name: read(f"RobotCmd.{name}") for name in COMMANDS}
        fields = self.controller.step(cmd, safety_ok=read("Di.xRelayOn"), fault_cause=read("Sim.xRobotFault"),
                                      stall=read("Sim.xRobotStall"), drop_part=read("Sim.xPartDrop"), dt=dt)
        self.beat = self.beat % 1_000_000 + 1
        fields["nBeat"] = self.beat
        # Every time, so a PLC reset does not quietly hand the job back to the simulated robot
        self.plc.write("Sim.xRobotExternal", True)
        self.plc.write_struct("RobotSts", {name: fields[name] for name in STRUCT})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", choices=("fake", "robodk"), default="fake")
    args = parser.parse_args()
    if args.backend == "robodk":
        from robot.robodk_arm import RoboDkArm
        arm = RoboDkArm()
    else:
        from robot.fake import FakeArm
        arm = FakeArm()
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "drill"))
    from tc_drill import TwinCatPlc
    plc = TwinCatPlc(Path(__file__).resolve().parent.parent / "plc/types.st")
    bridge, last = Bridge(plc, arm), time.monotonic()
    print("bridge running", flush=True)
    try:
        while True:
            time.sleep(0.01)
            now = time.monotonic()
            bridge.step(now - last)
            last = now
    finally:
        arm.update(False, False, 0.0)       # never leave the arm moving without the PLC


if __name__ == "__main__":
    main()
