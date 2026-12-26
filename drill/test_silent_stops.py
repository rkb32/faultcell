"""Stops that once had no alarm, or the wrong one: a drive that never enables, dies or flickers, an axis that never comes
to rest after Stop, and the robot's at-home signal dropping during homing. Found in review on 2026-12-25."""
import json
import shutil
from pathlib import Path

import pytest

from drill import START_UP, Operator, wait_running
from plc import LocalPlc

ROOT = Path(__file__).resolve().parent.parent
SO = Path.home() / "faultcell-tools" / "cell.so"
STOPPED, IDLE, ABORTED, JAM, ROBOT, NOT_AT_HOME, DRIVE = 2, 4, 9, 4, 8, 13, 14
NOT_HOMED = 3   # E_Block


@pytest.fixture
def cell(tmp_path):
    if not SO.exists():
        pytest.skip("needs the RuSTy build (build.sh)")
    so = tmp_path / "cell.so"
    shutil.copy(SO, so)   # a fresh copy is a fresh PLC
    plc = LocalPlc(so, ROOT / "plc/types.st")
    plc.run(0.5)
    return plc, Operator(plc), json.loads((ROOT / "alarms.json").read_text(encoding="utf-8"))


def seen(plc):
    return plc.read("Hmi.nState"), plc.read("Hmi.nFirstOut")


def recover(plc, op, alarms, number):
    assert seen(plc) == (ABORTED, number)
    assert not plc.read("Mon.xViolation")
    op.settle()
    for step in [*alarms[str(number)]["steps"], "HMI_RESET", "HMI_START"]:
        op.do(step)
    assert wait_running(plc, op, 2)


def start(plc, op):
    for step in START_UP:
        op.do(step)
    assert wait_running(plc, op, 2)


def moving(plc):
    for _ in range(3000):
        if abs(plc.read("AxisSts.rVel")) > 100:
            return
        plc.run(0.01)
    pytest.fail("the axis never moved")


def flicker_drive(plc, good, period):
    """A loose enable wire, until an alarm shows or 30 s pass. Left broken afterwards, as it is not repaired."""
    for _ in range(int(30 / period)):
        plc.write("Sim.xDriveDead", True)
        plc.run(period - good)
        plc.write("Sim.xDriveDead", False)
        plc.run(good)
        if plc.read("Hmi.nFirstOut"):
            break
    plc.write("Sim.xDriveDead", True)
    plc.run(1.0)


def test_drive_never_enables_on_reset(cell):
    plc, op, alarms = cell
    for step in START_UP[:5]:
        op.do(step)
    plc.write("Sim.xDriveDead", True)
    plc.write("Hmi.xCmdReset", True)
    plc.run(5.0)
    recover(plc, op, alarms, DRIVE)


def test_drive_dies_while_running(cell):
    plc, op, alarms = cell
    start(plc, op)
    moving(plc)
    plc.write("Sim.xDriveDead", True)
    plc.run(5.0)
    recover(plc, op, alarms, DRIVE)


def test_axis_never_rests_after_stop(cell):
    plc, op, alarms = cell
    start(plc, op)
    moving(plc)
    plc.write("Sim.xDriveNoStop", True)
    plc.write("Hmi.xCmdStop", True)
    plc.run(10.0)
    recover(plc, op, alarms, DRIVE)


def test_signal_lost_during_homing(cell):
    plc, op, alarms = cell
    for step in START_UP[:4]:
        op.do(step)
    plc.write("Hmi.xCmdHome", True)
    for _ in range(500):
        plc.run(0.01)
        if abs(plc.read("AxisSts.rVel")) > 20:
            break
    else:
        pytest.fail("homing never moved the axis")
    plc.write("Sim.xHomeSignalLost", True)
    plc.run(0.3)
    assert abs(plc.read("AxisSts.rVel")) < 1, "the axis kept homing without the robot at home"
    plc.run(3.0)
    recover(plc, op, alarms, NOT_AT_HOME)


def test_dead_drive_during_homing(cell):
    plc, op, alarms = cell
    for step in START_UP[:4]:
        op.do(step)
    plc.write("Sim.xDriveDead", True)
    plc.write("Hmi.xCmdHome", True)
    plc.run(5.0)
    recover(plc, op, alarms, DRIVE)   # not "homing failed" 20 s later


def test_axis_never_rests_after_another_fault(cell):
    plc, op, alarms = cell
    start(plc, op)
    moving(plc)
    plc.write("Sim.xDriveNoStop", True)
    plc.write("Sim.xRobotFault", True)
    plc.run(10.0)
    assert plc.read("Hmi.nState") == ABORTED   # the power was cut; the first alarm stays
    assert plc.read("Hmi.nFirstOut") == ROBOT
    op.settle()
    for step in [*alarms[str(ROBOT)]["steps"], "HMI_RESET"]:
        op.do(step)
    assert plc.read("Hmi.nBlock") == NOT_HOMED   # the power cut lost the home position: open point 26
    for step in ["HMI_HOME", "HMI_RESET", "HMI_START"]:
        op.do(step)
    assert wait_running(plc, op, 2)


@pytest.mark.parametrize("good, period", [(0.02, 0.5), (0.05, 1.0), (0.2, 1.1), (0.3, 0.6)])
def test_drive_flickers_mid_move(cell, good, period):
    """Always back within the 1 s limit. It showed as a jam after 10 s, and sent people into the cell to look for one."""
    plc, op, alarms = cell
    start(plc, op)
    moving(plc)
    flicker_drive(plc, good, period)
    recover(plc, op, alarms, DRIVE)


def test_drive_flickers_during_homing(cell):
    plc, op, alarms = cell
    for step in START_UP[:4]:
        op.do(step)
    plc.write("Hmi.xCmdHome", True)
    plc.run(0.2)
    flicker_drive(plc, 0.05, 0.5)
    recover(plc, op, alarms, DRIVE)   # not "homing failed" 20 s later


def test_drive_flickers_while_ready(cell):
    plc, op, alarms = cell
    for step in START_UP[:6]:
        op.do(step)
    assert plc.read("Hmi.nState") == IDLE
    flicker_drive(plc, 0.3, 0.6)
    recover(plc, op, alarms, DRIVE)


def test_two_short_drive_drops_do_not_stop_the_machine(cell):
    plc, op, _ = cell
    start(plc, op)
    moving(plc)
    for _ in range(2):
        plc.write("Sim.xDriveDead", True)
        plc.run(0.1)
        plc.write("Sim.xDriveDead", False)
        plc.run(0.3)
    assert wait_running(plc, op, 3)


def test_jam_after_one_drive_drop_is_still_a_jam(cell):
    plc, op, alarms = cell
    start(plc, op)
    moving(plc)
    plc.write("Sim.xDriveDead", True)
    plc.run(0.1)
    plc.write("Sim.xDriveDead", False)
    moving(plc)
    plc.write("Sim.xJam", True)
    plc.run(12.0)
    recover(plc, op, alarms, JAM)
