"""Gaps found by drill/hunt.py: single-change bugs in control.st that the whole suite and the full drill let through.
Run in Linux/WSL: python3 -m pytest -q test_survivors.py
"""
import pytest

from drill import ROOT
from test_drill import build
from test_robot import alarm, block, fresh, machine, picking, until


@pytest.fixture(scope="module")
def so(tmp_path_factory):
    return str(build(ROOT / "plc", tmp_path_factory.mktemp("survivors") / "cell.so"))


def moving(plc):
    return lambda: plc.read("Hmi.nSeq") in (0, 4) and abs(plc.read("AxisSts.rVel")) > 20


def stop(plc, op):
    plc.write("Hmi.xCmdStop", True)
    until(plc, lambda: op.state() == "STOPPED")
    op.settle()


def home_signal_lost_in_a_move(so):
    plc, _ = machine(so)
    until(plc, moving(plc))
    plc.write("Sim.xHomeSignalLost", True)
    return until(plc, lambda: plc.read("Hmi.nFirstOut")), alarm(plc)


def test_a_held_move_is_explained_quickly(so):
    waited, name = fresh(home_signal_lost_in_a_move, so)
    assert name == "ROBOT_NOT_AT_HOME" and waited < 3.0


def robot_home_after_stop_while_picking(so):
    plc, op = machine(so)
    until(plc, picking(plc))
    stop(plc, op)
    parts = plc.read("Part.nSerial")
    op.do("HMI_ROBOT_HOME")
    return plc.read("Hmi.nSeq"), plc.read("Part.nSerial") - parts


def test_robot_home_starts_the_part_again(so):
    # back to the first step, and the part the home program threw away is not counted as made
    assert fresh(robot_home_after_stop_while_picking, so) == (0, 0)


def robot_home_while_running(so):
    plc, _ = machine(so)
    until(plc, moving(plc))
    plc.write("Hmi.xCmdRobotHome", True)
    plc.run(0.05)
    return block(plc), plc.read("Hmi.xRobotHoming")


def test_robot_home_is_refused_while_running(so):
    assert fresh(robot_home_while_running, so) == ("WRONG_STATE", False)


def reset_while_homing(so):
    plc, op = machine(so)
    stop(plc, op)
    plc.write("Hmi.xCmdHome", True)
    plc.run(0.05)
    homing = plc.read("Hmi.xHoming")
    plc.write("Hmi.xCmdReset", True)
    plc.run(0.05)
    return homing, block(plc)


def test_reset_while_homing_says_wrong_state(so):
    assert fresh(reset_while_homing, so) == (True, "WRONG_STATE")
