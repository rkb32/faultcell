"""A jam in the last millimetres of a move leaves less lag than the following-error limit. It must still alarm.
Found by the FAT on TwinCAT on 2026-12-25: the machine stayed in EXECUTE with no alarm."""
import json
import shutil
from pathlib import Path

import pytest

from drill import START_UP, Operator, wait_running
from plc import LocalPlc

ROOT = Path(__file__).resolve().parent.parent
SO = Path.home() / "faultcell-tools" / "cell.so"
JAM, EXECUTE, ABORTED, FOLLOWING = "Sim.xJam", 6, 9, 4


@pytest.mark.skipif(not SO.exists(), reason="needs the RuSTy build (build.sh)")
@pytest.mark.parametrize("short_mm", [0.5, 2.0, 5.0, 9.0, 40.0])
@pytest.mark.parametrize("target", [100.0, 950.0])
def test_jam_near_the_end_of_a_move(tmp_path, target, short_mm):
    so = tmp_path / "cell.so"
    shutil.copy(SO, so)   # a fresh copy is a fresh PLC
    plc = LocalPlc(so, ROOT / "plc/types.st")
    alarms = json.loads((ROOT / "alarms.json").read_text(encoding="utf-8"))
    plc.run(0.5)
    op = Operator(plc)
    for step in START_UP:
        op.do(step)
    assert wait_running(plc, op, 2)
    toward = 1 if target > 500 else -1
    for _ in range(20000):
        if plc.read("AxisSts.rVel") * toward > 1 and 0 < (target - plc.read("AxisSts.rPos")) * toward <= short_mm:
            break
        plc.run(0.01)
    else:
        pytest.fail("never got there")
    plc.write(JAM, True)
    plc.run(10.0)
    assert (plc.read("Hmi.nState"), plc.read("Hmi.nFirstOut")) == (ABORTED, FOLLOWING)
    op.settle()
    for step in alarms[str(FOLLOWING)]["steps"] + ["HMI_RESET", "HMI_START"]:
        op.do(step)
    assert wait_running(plc, op, 2)
