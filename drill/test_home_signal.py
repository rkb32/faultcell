"""The robot's at-home signal drops while the axis is moving. The axis is held, and that must raise an alarm.
Found in review on 2026-12-25: the machine stayed in EXECUTE with no alarm."""
import json
import shutil
from pathlib import Path

import pytest

from drill import START_UP, Operator, wait_running
from plc import LocalPlc

ROOT = Path(__file__).resolve().parent.parent
SO = Path.home() / "faultcell-tools" / "cell.so"
EXECUTE, ABORTED, NOT_AT_HOME = 6, 9, 13


@pytest.mark.skipif(not SO.exists(), reason="needs the RuSTy build (build.sh)")
def test_home_signal_lost_mid_move(tmp_path):
    so = tmp_path / "cell.so"
    shutil.copy(SO, so)   # a fresh copy is a fresh PLC
    plc = LocalPlc(so, ROOT / "plc/types.st")
    alarms = json.loads((ROOT / "alarms.json").read_text(encoding="utf-8"))
    plc.run(0.5)
    op = Operator(plc)
    for step in START_UP:
        op.do(step)
    assert wait_running(plc, op, 2)
    for _ in range(3000):
        if abs(plc.read("AxisSts.rVel")) > 100:
            break
        plc.run(0.01)
    else:
        pytest.fail("the axis never moved")
    plc.write("Sim.xHomeSignalLost", True)
    plc.run(10.0)
    assert (plc.read("Hmi.nState"), plc.read("Hmi.nFirstOut")) == (ABORTED, NOT_AT_HOME)
    assert not plc.read("Mon.xViolation")
    op.settle()
    for step in alarms[str(NOT_AT_HOME)]["steps"] + ["HMI_RESET", "HMI_START"]:
        op.do(step)
    assert wait_running(plc, op, 2)
