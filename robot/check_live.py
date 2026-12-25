"""The external robot on the running TwinCAT PLC: parts are made, a robot fault recovers, a dead bridge faults it.

Usage (on the TwinCAT machine, from the project folder): python -m robot.check_live --backend fake|robodk
Resets the PLC at the start and at the end.
"""
import argparse
import json
import subprocess
import sys
import time

from robot.conftest import ROOT       # puts drill/ on the path

from drill import START_UP, Operator, wait_running
from tc_drill import TwinCatPlc


def wait_for(condition, timeout):
    end = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < end, "condition never came true"
        time.sleep(0.05)


def bridge(backend):
    process = subprocess.Popen([sys.executable, "-m", "robot.bridge", "--backend", backend], cwd=ROOT,
                               stdout=subprocess.PIPE, text=True)
    assert process.stdout.readline().strip() == "bridge running", "the bridge did not start"
    return process


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", choices=("fake", "robodk"), default="fake")
    backend = parser.parse_args().backend
    alarms = json.loads((ROOT / "alarms.json").read_text(encoding="utf-8"))
    plc = TwinCatPlc(ROOT / "plc/types.st")
    plc.reset()
    process = bridge(backend)
    failed = []

    def check(name, ok, detail):
        print(f"{'PASS' if ok else 'FAIL'}  {name}: {detail}", flush=True)
        if not ok:
            failed.append(name)

    def recover(op):
        number = plc.read("Hmi.nFirstOut")
        op.settle()
        for step in alarms[str(number)]["steps"] + ["HMI_RESET", "HMI_START"]:
            op.do(step)
        return wait_running(plc, op, 2)

    try:
        op = Operator(plc)
        plc.run(0.5)
        for step in START_UP:
            op.do(step)
        check("starts", wait_running(plc, op, 2), f"external {plc.read('Sim.xRobotExternal')}")
        serial = plc.read("Part.nSerial")
        plc.run(30.0)
        made = plc.read("Part.nSerial") - serial
        check("makes parts", made >= 3 and not plc.read("Mon.xViolation"), f"{made} in 30 s, no motion violation")

        plc.write("Sim.xRobotFault", True)
        wait_for(lambda: plc.read("Hmi.nFirstOut"), 10)
        number = plc.read("Hmi.nFirstOut")
        check("robot fault", number == 8 and recover(op), f"alarm {number}, recovered by its steps")

        process.kill()
        process.wait()
        wait_for(lambda: plc.read("Hmi.nFirstOut"), 10)
        number, home = plc.read("Hmi.nFirstOut"), plc.read("RobotSts.xAtHome")
        check("dead bridge", number == 8 and not home, f"alarm {number}, at home {home}")
        process = bridge(backend)
        serial = plc.read("Part.nSerial")
        running = recover(op)
        plc.run(15.0)
        check("bridge restarted", running and plc.read("Part.nSerial") > serial and not plc.read("Mon.xViolation"),
              f"{plc.read('Part.nSerial') - serial} parts after recovery")
    finally:
        process.kill()
        plc.reset()
    print(f"DONE, {len(failed)} failed ({backend})")
    sys.exit(bool(failed))


if __name__ == "__main__":
    main()
