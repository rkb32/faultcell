"""The simulated camera server really connected to the PLC test build, through the bridge.
Run in Linux/WSL: python3 -m pytest -q test_bridge.py"""
import sys
import time

import pytest

from drill import ROOT, START_UP, Operator
from plc import LocalPlc
from test_drill import build
from test_robot import fresh

sys.path.insert(0, str(ROOT))
from vision.bridge import Bridge                        # noqa: E402
from vision.client import VisionClient                  # noqa: E402
from vision.server import CameraServer, build as camera  # noqa: E402


@pytest.fixture(scope="module")
def so(tmp_path_factory):
    return str(build(ROOT / "plc", tmp_path_factory.mktemp("bridge") / "cell.so"))


class Cell:
    def __init__(self, so):
        self.core = camera(inspect_timeout=10.0)[0]
        self.server = CameraServer(self.core).start()
        self.plc = LocalPlc(so, ROOT / "plc/types.st")
        self.bridge = Bridge(self.plc, VisionClient(port=self.server.port, result_timeout=1.5))
        self.say("ONLINE 1")
        self.say("SIM NEST 3 6")
        op = Operator(self.plc)
        for step in START_UP:
            op.do(step)

    def say(self, line):
        reply = self.core.handle(line)
        assert reply.startswith("200"), (line, reply)

    def run(self, until, bridge=True, timeout=25.0):
        """PLC and bridge take turns, no faster than real time, so the PLC's timeouts mean what they say."""
        end = time.monotonic() + timeout
        while not until():
            assert time.monotonic() < end, f"never came true, alarm {self.alarm()}"
            began = time.monotonic()
            self.plc.run(0.01)
            if bridge:
                self.bridge.step()
            time.sleep(max(0.0, 0.01 - (time.monotonic() - began)))

    def alarm(self):
        return self.plc.enums["E_Fault"][self.plc.read("Hmi.nFirstOut")]

    def part(self):
        """Run until the next part is finished. Returns (PLC result, PLC code, what was really there)."""
        serial = self.plc.read("Part.nSerial")
        self.run(lambda: self.plc.read("Part.nSerial") != serial)
        return (self.plc.enums["E_PartResult"][self.plc.read("Part.nResult")], self.plc.read("Part.nCode"),
                self.core.source.truth)


def parts_match_what_was_there(so):
    cell, rows = Cell(so), []
    for kind in ("good", "good", "missing_hole", "good", "hole_size", "missing_notch", "good"):
        cell.say(f"SIM {kind} {100 + len(rows)}")
        result, code, truth = cell.part()
        rows.append((kind, result, code == truth.code))
    return rows


def the_limit_is_where_it_says(so):
    cell, rows = Cell(so), []
    for x, y, angle in ((4.9, 0, 0), (5.1, 0, 0), (0, -4.9, 0), (0, -5.1, 0), (0, 0, 9.5), (0, 0, 10.5)):
        cell.say(f"SIM AT {x} {y} {angle}")
        rows.append((x, y, angle, cell.part()[0]))
    return rows


def bridge_stops(so):
    cell = Cell(so)
    cell.part()
    cell.run(lambda: cell.alarm() != "NONE", bridge=False)
    return cell.alarm()


def left_over_result(so):
    """Something writes a passing result with last time's number while the PLC waits for a new one."""
    cell = Cell(so)
    cell.part()
    old = cell.plc.read("VisionCmd.nRequest")
    cell.run(lambda: cell.plc.read("VisionCmd.xTrigger"))
    cell.plc.write_struct("VisionSts", {"xReady": False, "xDone": True, "xPass": True, "nCode": 7, "nRequest": old})
    before = cell.plc.read("Part.nSerial")

    def over():     # a camera that otherwise behaves: it drops done when the PLC drops the trigger
        if not cell.plc.read("VisionCmd.xTrigger"):
            cell.plc.write("VisionSts.xDone", False)
        return cell.alarm() != "NONE" or cell.plc.read("Part.nSerial") != before

    cell.run(over, bridge=False)
    return cell.alarm(), cell.plc.read("Part.nSerial") - before, old


def dirty_labels(so):
    cell = Cell(so)
    cell.say("SIM code_damaged 5")
    cell.run(lambda: cell.alarm() != "NONE", timeout=60.0)
    return cell.alarm()


def test_parts_match_what_was_there(so):
    rows = fresh(parts_match_what_was_there, so)
    assert [(k, r) for k, r, _ in rows] == [(k, "GOOD" if k == "good" else "VISION_REJECT") for k, _, _ in rows]
    assert all(same for _, _, same in rows), rows


def test_the_offset_limit_is_where_it_says(so):
    rows = fresh(the_limit_is_where_it_says, so)
    assert [r[3] for r in rows] == ["GOOD", "VISION_REJECT"] * 3, rows


def test_a_stopped_bridge_raises_the_camera_alarm(so):
    assert fresh(bridge_stops, so) == "VISION_TIMEOUT"


def test_a_left_over_result_is_never_accepted(so):
    alarm, finished, old = fresh(left_over_result, so)
    assert old >= 1 and alarm == "VISION_TIMEOUT" and finished == 0


def test_three_unreadable_labels_stop_the_machine(so):
    assert fresh(dirty_labels, so) == "VISION_NO_READ"
