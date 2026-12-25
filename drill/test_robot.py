"""Robot, camera and interlock behaviour, scan by scan. Run in Linux/WSL: python3 -m pytest -q test_robot.py"""
import os
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context

import pytest

from drill import ROOT, START_UP, STD, Operator
from plc import LocalPlc
from test_drill import build

SCAN = 0.01


@pytest.fixture(scope="module")
def so(tmp_path_factory):
    return str(build(ROOT / "plc", tmp_path_factory.mktemp("robot") / "cell.so"))


def fresh(scenario, so):
    """Run a scenario in a new process, so it gets a PLC that has just been switched on."""
    os.environ["LD_LIBRARY_PATH"] = str(STD)
    with ProcessPoolExecutor(1, mp_context=get_context("spawn")) as pool:
        return pool.submit(scenario, so).result()


def machine(so, steps=START_UP):
    plc = LocalPlc(so, ROOT / "plc/types.st")
    op = Operator(plc)
    for step in steps:
        op.do(step)
    return plc, op


def until(plc, condition, timeout=30.0):
    """Scan until the condition holds. Returns the time it took."""
    waited = 0.0
    while not condition():
        plc.run(SCAN)
        waited += SCAN
        assert waited < timeout, "condition never came true"
    return waited


def picking(plc):
    return lambda: plc.read("Hmi.nSeq") == 2 and not plc.read("RobotSts.xAtHome")


def alarm(plc):
    return plc.enums["E_Fault"][plc.read("Hmi.nFirstOut")]


def block(plc):
    return plc.enums["E_Block"][plc.read("Hmi.nBlock")]


def thirty_seconds(so):
    plc, _ = machine(so)
    seen = {"both": 0, "robot": 0, "axis": 0, "bad_start": 0, "programs": set()}
    for _ in range(3000):
        plc.run(SCAN)
        out, moving = not plc.read("RobotSts.xAtHome"), abs(plc.read("AxisSts.rVel")) > 0.5
        seen["both"] += out and moving
        seen["robot"] += out
        seen["axis"] += moving
        if plc.read("RobotCmd.xStart"):
            seen["programs"].add(plc.read("RobotCmd.nProgram"))
            seen["bad_start"] += moving or abs(plc.read("AxisSts.rPos") - 100.0) > 1.0
    return seen, plc.read("Mon.xViolation"), plc.read("Part.nSerial"), plc.read("Hmi.nGood")


def test_robot_and_axis_never_move_in_the_same_area(so):
    seen, violation, serial, good = fresh(thirty_seconds, so)
    assert seen["both"] == 0 and seen["bad_start"] == 0 and not violation
    assert seen["robot"] > 500 and seen["axis"] > 500 and seen["programs"] == {1, 2}  # both really moved
    assert serial == good >= 3


def ready_but_not_started(so):
    plc, op = machine(so, START_UP[:-1])
    state, moved = op.state(), 0
    for _ in range(1000):
        plc.run(SCAN)
        moved += plc.read("RobotSts.xRunning") or not plc.read("RobotSts.xAtHome")
    return state, moved


def recovered_but_not_started(so):
    plc, op = machine(so)
    until(plc, picking(plc))
    plc.write("Sim.xEStopPressed", True)
    op.settle()
    for step in ("RELEASE_ESTOP", "PRESS_RELAY_RESET", "HMI_CLEAR", "HMI_ROBOT_RESET"):
        op.do(step)
    away, moved = not plc.read("RobotSts.xAtHome"), 0
    for _ in range(500):  # reset and enabled, but nobody pressed Home or Start
        plc.run(SCAN)
        moved += plc.read("RobotSts.xRunning")
    op.do("HMI_START")
    return away, moved, block(plc), plc.read("Mon.xViolation")


def test_robot_does_not_move_without_a_fresh_start(so):
    assert fresh(ready_but_not_started, so) == ("IDLE", 0)
    assert fresh(recovered_but_not_started, so) == (True, 0, "WRONG_STATE", False)


def stalled_robot(so):
    plc, _ = machine(so)
    until(plc, picking(plc))
    plc.write("Sim.xRobotStall", True)
    return until(plc, lambda: plc.read("Hmi.nFirstOut")), alarm(plc)


def dead_camera(so):
    plc, _ = machine(so)
    plc.write("Sim.xVisionDead", True)
    until(plc, lambda: plc.read("Hmi.nSeq") == 1)
    return until(plc, lambda: plc.read("Hmi.nFirstOut")), alarm(plc)


def test_timeouts(so):
    waited, name = fresh(stalled_robot, so)
    assert name == "ROBOT_TIMEOUT" and 4.5 < waited < 5.1
    waited, name = fresh(dead_camera, so)
    assert name == "VISION_TIMEOUT" and 1.9 < waited < 2.1


def robot_stop_time(so):
    plc, _ = machine(so)
    until(plc, picking(plc))
    plc.run(0.3)
    plc.write("Sim.xEStopPressed", True)
    plc.run(0.2)
    stopped = not plc.read("RobotSts.xRunning") and not plc.read("RobotCmd.xEnable")
    plc.run(5.0)
    return stopped, plc.read("RobotSts.xAtHome"), plc.read("Mon.xViolation"), alarm(plc)


def test_safety_relay_stops_the_robot_where_it_is(so):
    assert fresh(robot_stop_time, so) == (True, False, False, "ESTOP")


def axis_home_with_arm_out(so):
    plc, op = machine(so)
    until(plc, picking(plc))
    plc.write("Sim.xEStopPressed", True)
    op.settle()
    for step in ("RELEASE_ESTOP", "PRESS_RELAY_RESET", "HMI_CLEAR", "HMI_HOME"):
        op.do(step)
    first = block(plc), plc.read("AxisSts.rVel")
    plc.write("Hmi.xJogPos", True)
    plc.run(1.0)
    plc.write("Hmi.xJogPos", False)
    return first, block(plc), abs(plc.read("AxisSts.rVel")) < 0.5


def test_axis_may_not_move_while_the_arm_is_out(so):
    first, jog, still = fresh(axis_home_with_arm_out, so)
    assert first[0] == jog == "ROBOT_NOT_HOME" and abs(first[1]) < 0.5 and still


def records(so):
    plc, _ = machine(so)
    out, flag = [], plc.read("Part.xNew")
    for tag in (None, "Sim.xVisionReject", "Sim.xVisionNoRead", None):
        for name in ("Sim.xVisionReject", "Sim.xVisionNoRead"):
            plc.write(name, name == tag)
        until(plc, lambda: plc.read("Part.xNew") != flag)
        flag = plc.read("Part.xNew")
        out.append((plc.read("Part.nSerial"), plc.read("Part.nResult"), plc.read("Part.nCode") > 0,
                    round(plc.read("Part.rCycle"), 1)))
    return out, [plc.read(f"Hmi.{n}") for n in ("nGood", "nReject", "nNoRead")], alarm(plc)


def test_every_part_gets_one_record(so):
    rows, counts, fault = fresh(records, so)
    assert [r[:3] for r in rows] == [(1, 1, True), (2, 2, True), (3, 3, False), (4, 1, True)]
    assert counts == [2, 1, 1] and fault == "NONE"
    assert all(8 < r[3] < 10 for r in rows[1:]), rows


def stop_while_picking(so):
    plc, op = machine(so)
    until(plc, picking(plc))
    plc.write("Hmi.xCmdStop", True)
    op.settle()
    stopped = op.state(), plc.read("RobotSts.xAtHome"), plc.read("RobotSts.xGripOk"), plc.read("Part.nSerial")
    for step in ("HMI_RESET", "HMI_START"):
        op.do(step)
    until(plc, lambda: plc.read("Part.nSerial") == 1, 5.0)
    return stopped, alarm(plc), plc.read("Mon.xViolation")


def test_stop_lets_the_robot_finish_and_keeps_the_part(so):
    assert fresh(stop_while_picking, so) == (("STOPPED", True, True, 0), "NONE", False)
