"""The external robot path on the PLC test build, with the fake arm. PLC and bridge take turns, one scan each, so
the result does not depend on the speed of the PC. Run in Linux/WSL: python3 -m pytest -q robot"""
import json
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context

import pytest

from robot.bridge import STRUCT, Bridge
from robot.fake import FakeArm

from drill import ROOT, START_UP, STD, Operator, build_cases, run_case      # drill/ is on the path, see conftest.py
from plc import CTYPE, LocalPlc, parse_types
from test_drill import build

SCAN = 0.01
ALARMS = json.loads((ROOT / "alarms.json").read_text(encoding="utf-8"))


class Linked(LocalPlc):
    def __init__(self, so, arm=None):
        super().__init__(so, ROOT / "plc/types.st")
        self.alive, self.bridge = True, Bridge(self, arm or FakeArm())

    def run(self, seconds):
        for _ in range(max(1, round(seconds / SCAN))):
            super().run(SCAN)
            if self.alive:
                self.bridge.step(SCAN)

    def until(self, condition, timeout=30.0):
        waited = 0.0
        while not condition():
            self.run(SCAN)
            waited += SCAN
            assert waited < timeout, "condition never came true"
        return waited

    def name(self, enum, tag):
        return self.enums[enum][self.read(tag)]


@pytest.fixture(scope="module")
def so(tmp_path_factory):
    return str(build(ROOT / "plc", tmp_path_factory.mktemp("external") / "cell.so"))


def pool(workers):
    os.environ["LD_LIBRARY_PATH"] = str(STD)
    return ProcessPoolExecutor(workers, mp_context=get_context("spawn"), max_tasks_per_child=1)


def fresh(scenario, so):
    with pool(1) as processes:
        return processes.submit(scenario, so).result()


def started(so, arm=None):
    plc = Linked(so, arm)
    op = Operator(plc)
    for step in START_UP:
        op.do(step)
    return plc, op


def drill_case(case):
    return run_case(case, Linked(case["so"]))


def test_status_struct_matches_types_st():
    layout = parse_types((ROOT / "plc/types.st").read_text(encoding="utf-8"))[0]["RobotSts"]._fields_
    assert tuple(n for n, _ in layout) == STRUCT
    kinds = [t for _, t in layout]
    assert kinds == sorted(kinds, key=lambda t: t != CTYPE["BOOL"])     # no BOOL after a DINT


def test_every_fault_recovers_with_the_external_robot(so):
    enums = parse_types((ROOT / "plc/types.st").read_text(encoding="utf-8"))[1]
    cases = build_cases(ALARMS, enums, so, quick=True)
    with pool(min(6, os.cpu_count() or 1)) as processes:
        results = list(processes.map(drill_case, cases))
    assert len(results) == 70   # 14 faults at 5 moments
    assert [r for r in results if r["result"] != "OK" or r["alarm"] != r["fault"]] == []


def normal_run(so):
    plc, _ = started(so)
    moved = 0
    for _ in range(3000):
        plc.run(SCAN)
        moved += plc.read("RobotSts.xMoving")
    return (plc.read("Sim.xRobotExternal"), moved, plc.read("Part.nSerial"), plc.name("E_Fault", "Hmi.nFirstOut"),
            plc.read("Mon.xViolation"))


def test_parts_are_made_and_the_monitor_stays_quiet(so):
    external, moved, parts, alarm, violation = fresh(normal_run, so)
    assert external and moved > 300 and parts >= 3 and alarm == "NONE" and not violation


def bridge_dies(args_so, when):
    plc, op = started(args_so)
    if when == "picking":
        plc.until(lambda: plc.read("Hmi.nSeq") == 2 and plc.read("RobotSts.xAway"))
    else:                                               # arm at home, pallet on its way
        plc.until(lambda: abs(plc.read("AxisSts.rVel")) > 100.0 and plc.read("RobotSts.xAtHome"))
    plc.alive = False
    waited = plc.until(lambda: plc.read("Hmi.nFirstOut"))
    op.settle()
    lost = (plc.name("E_Fault", "Hmi.nFirstOut"), plc.read("RobotSts.xAtHome"), plc.read("RobotSts.xFault"),
            plc.read("Mon.xViolation"))
    refused = []
    for step in ("HMI_CLEAR", "HMI_ROBOT_RESET", "HMI_HOME"):
        op.do(step)
        refused.append(plc.name("E_Block", "Hmi.nBlock"))
    still = plc.read("AxisSts.rVel")                    # the arm is not known to be home: the axis must not move

    plc.alive, plc.bridge = True, Bridge(plc, plc.bridge.controller.arm)    # restarted, the arm is where it was
    for step in ("HMI_ROBOT_RESET", "HMI_ROBOT_HOME", "HMI_RESET", "HMI_START"):
        op.do(step)
    serial = plc.read("Part.nSerial")
    plc.until(lambda: plc.read("Part.nSerial") > serial)
    return waited, lost, refused, abs(still) < 0.5, plc.read("Mon.xViolation")


def dies_picking(so):
    return bridge_dies(so, "picking")


def dies_moving(so):
    return bridge_dies(so, "moving")


@pytest.mark.parametrize("scenario", [dies_picking, dies_moving])
def test_a_dead_bridge_faults_the_robot_and_clears_at_home(so, scenario):
    waited, lost, refused, still, violation = fresh(scenario, so)
    assert 0.45 < waited < 0.6
    assert lost == ("ROBOT_FAULT", False, True, False)
    assert refused == ["OK", "ROBOT_FAULTED", "ROBOT_NOT_HOME"] and still and not violation


class Runaway(FakeArm):
    """Keeps swinging when told to stop."""
    loose = False

    def update(self, go, to_work, dt):
        super().update(go or self.loose, to_work, dt)
        if self.loose:
            self.moving = True


def runaway(so):
    plc, _ = started(so, Runaway())
    plc.bridge.controller.arm.loose = True
    plc.write("Sim.xEStopPressed", True)
    plc.run(1.0)
    return plc.read("Mon.xViolation"), plc.name("E_Violation", "Mon.nCause")


def test_the_motion_monitor_sees_the_external_arm(so):
    assert fresh(runaway, so) == (True, "ROBOT_MOVED")
