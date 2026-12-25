"""The robot's at-home signal drops or flickers. Every case must end in an alarm whose steps recover the machine.
Found in review on 2026-12-25: the machine waited with no alarm."""
import json
import shutil
from pathlib import Path

import pytest

from drill import START_UP, Operator, wait_running
from plc import LocalPlc

ROOT = Path(__file__).resolve().parent.parent
SO = Path.home() / "faultcell-tools" / "cell.so"
EXECUTE, ABORTED, NOT_AT_HOME = 6, 9, 13


@pytest.fixture
def cell(tmp_path):
    if not SO.exists():
        pytest.skip("needs the RuSTy build (build.sh)")
    so = tmp_path / "cell.so"
    shutil.copy(SO, so)   # a fresh copy is a fresh PLC
    plc = LocalPlc(so, ROOT / "plc/types.st")
    plc.run(0.5)
    return plc, Operator(plc), json.loads((ROOT / "alarms.json").read_text(encoding="utf-8"))


def start_and_wait_for_motion(plc, op):
    for step in START_UP:
        op.do(step)
    assert wait_running(plc, op, 2)
    for _ in range(3000):
        if abs(plc.read("AxisSts.rVel")) > 100:
            return
        plc.run(0.01)
    pytest.fail("the axis never moved")


def recover(plc, op, alarms, then=()):
    assert (plc.read("Hmi.nState"), plc.read("Hmi.nFirstOut")) == (ABORTED, NOT_AT_HOME)
    assert not plc.read("Mon.xViolation")
    op.settle()
    for step in [*alarms[str(NOT_AT_HOME)]["steps"], *then, "HMI_RESET", "HMI_START"]:
        op.do(step)
    assert wait_running(plc, op, 2)


def test_signal_lost_mid_move(cell):
    plc, op, alarms = cell
    start_and_wait_for_motion(plc, op)
    plc.write("Sim.xHomeSignalLost", True)
    plc.run(10.0)
    recover(plc, op, alarms)


@pytest.mark.parametrize("good, period", [(0.02, 0.5), (0.05, 1.0), (0.2, 1.5)])
def test_flickering_signal_mid_move(cell, good, period):
    """A loose wire: the signal comes back often enough to restart the short timer."""
    plc, op, alarms = cell
    start_and_wait_for_motion(plc, op)
    for _ in range(int(30 / period)):
        plc.write("Sim.xHomeSignalLost", True)
        plc.run(period - good)
        plc.write("Sim.xHomeSignalLost", False)
        plc.run(good)
        if plc.read("Hmi.nFirstOut"):
            break
    plc.write("Sim.xHomeSignalLost", True)   # still broken until it is repaired
    plc.run(1.0)
    recover(plc, op, alarms)


def test_signal_lost_before_robot_home(cell):
    """From power-up: the robot reports homed, the signal does not. The operator must be told."""
    plc, op, alarms = cell
    plc.write("Sim.xHomeSignalLost", True)
    for step in ("PRESS_RELAY_RESET", "HMI_CLEAR", "HMI_ROBOT_RESET", "HMI_ROBOT_HOME"):
        op.do(step)
    plc.run(5.0)
    recover(plc, op, alarms, then=["HMI_HOME"])   # after power-up the axis is not homed either
