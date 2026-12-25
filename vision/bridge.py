"""Moves the handshake between the PLC and the camera server: PLC trigger out, camera result back.

Usage (on the TwinCAT machine): python -m vision.bridge --port 5300
The result goes into VisionSts in one write, so the PLC never sees half of it. It carries the number of the request it
answers; the PLC ignores any other number. If the bridge stops, no result arrives and the PLC raises its camera alarm.
"""
import argparse
import sys
import time
from dataclasses import asdict
from pathlib import Path

from vision.client import VisionClient

# Field order of ST_VisionSts in plc/types.st. No padding is needed: 4 BOOL, DINT, 3 LREAL, 2 DINT
STRUCT = ("xReady", "xBusy", "xDone", "xPass", "nCode", "rX", "rY", "rAngle", "nError", "nRequest")


class Bridge:
    """`plc` needs read(tag), write(tag, value) and write_struct(group, values)."""

    def __init__(self, plc, client):
        self.plc, self.client, self.request, self.old = plc, client, 0, False
        plc.write("Sim.xVisionExternal", True)      # switch the simulated camera off

    def step(self):
        trigger = bool(self.plc.read("VisionCmd.xTrigger"))
        if trigger and not self.old:
            self.request = self.plc.read("VisionCmd.nRequest")
        self.old = trigger
        fields = asdict(self.client.poll(trigger))
        fields["nRequest"] = self.request if fields["xDone"] else 0
        self.plc.write_struct("VisionSts", {name: fields[name] for name in STRUCT})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5300)
    args = parser.parse_args()
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "drill"))
    from tc_drill import TwinCatPlc
    plc = TwinCatPlc(Path(__file__).resolve().parent.parent / "plc/types.st")
    bridge = Bridge(plc, VisionClient(args.host, args.port, result_timeout=1.5))  # below the PLC's 2 s
    print("bridge running", flush=True)
    while True:
        bridge.step()
        time.sleep(0.01)


if __name__ == "__main__":
    main()
