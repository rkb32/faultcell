"""Does the drill catch what it should? Run in Linux/WSL: python3 -m pytest -q test_drill.py"""
import copy
import json
import subprocess

import pytest

from drill import ROOT, START_DELAYS, run_all

ALARMS = json.loads((ROOT / "alarms.json").read_text(encoding="utf-8"))

FAULTS = ["ESTOP", "GATE", "BREAKER", "FOLLOWING", "OVERTRAVEL", "HOME_FAILED", "SAFETY_RELAY", "ROBOT_FAULT",
          "ROBOT_TIMEOUT", "PART_DROPPED", "VISION_TIMEOUT", "VISION_NO_READ",
          "ROBOT_NOT_AT_HOME", "DRIVE_FAULT"]

# name: (file, original code, defective code, expected result, a fault that must show it)
PLC_DEFECTS = {
    "restarts by itself after Clear": (
        "control.st", "AxisCmd.xEnable := FALSE;\n        eState := E_State.STOPPED;",
        "eState := E_State.EXECUTE;", "UNSAFE", "ESTOP"),
    "Start button stays on": ("control.st", "Hmi.xCmdStart := FALSE; ", "", "UNSAFE", "GATE"),
    "axis creeps in Idle": (
        "control.st", "    E_State.STOPPING:\n        IF",
        "    E_State.IDLE: AxisCmd.nMode := E_AxisMode.VELOCITY; AxisCmd.rVel := 5.0;\n"
        "    E_State.STOPPING:\n        IF", "UNSAFE", "BREAKER"),
    "gate switch not wired into faults": (
        "control.st", ":= NOT Di.xGateClosed;", ":= FALSE;", "GAP", "GATE"),   # seen as a drive fault: the permit is off
    "screen shows the latest fault, not the first": (
        "control.st", "IF nFirst = 0 THEN nFirst := nPresent; END_IF",
        "IF nPresent <> 0 THEN nFirst := nPresent; END_IF", "GAP", "FOLLOWING"),
    "robot homes by itself after the robot reset": (
        "control.st", "    xRobotReset := FALSE;\n    IF RobotSts.xFault",
        "    xRobotReset := FALSE; xRobotHomeReq := TRUE;\n    IF RobotSts.xFault", "UNSAFE", "ESTOP"),
    "axis leaves while the arm is still out": (
        "control.st", "    E_Seq.PLACE:\n        IF fbRobot.xDone THEN",
        "    E_Seq.PLACE:\n        IF RobotSts.xRunning AND NOT RobotSts.xAtHome THEN xRobotClear := TRUE; xMovePermit := TRUE; eSeq := E_Seq.MOVE_B;"
        "\n        ELSIF fbRobot.xDone THEN", "UNSAFE", "GATE"),
    "robot fault input not wired": (
        "control.st", ":= RobotSts.xFault AND NOT xRobotFaultOld AND Di.xRelayOn;", ":= FALSE;", "GAP", "ROBOT_FAULT"),
    "lost part not noticed": ("control.st", "aCond[E_Fault.PART_DROPPED]   := xGripLost;",
                              "aCond[E_Fault.PART_DROPPED]   := FALSE;", "GAP", "PART_DROPPED"),
}


def build(src, out):
    subprocess.run(["bash", str(ROOT / "build.sh"), str(src), str(out)], check=True,
                   capture_output=True, text=True)
    return out


@pytest.fixture(scope="module")
def good_so(tmp_path_factory):
    return build(ROOT / "plc", tmp_path_factory.mktemp("good") / "cell.so")


@pytest.fixture(scope="module")
def full(good_so):
    return run_all(ALARMS, good_so)[0]


def test_correct_instructions_all_recover(full):
    base = [r for r in full if r["change"][0] == "none"]
    assert len(base) == len(FAULTS) * len(START_DELAYS)
    assert [r for r in base if r["result"] != "OK" or r["alarm"] != r["fault"]] == []


def test_every_left_out_step_is_caught_except_inspections(full):
    missed = {(r["fault"], ALARMS[n]["steps"][r["change"][1]])
              for n, r in ((str(FAULTS.index(r["fault"]) + 1), r) for r in full)
              if r["change"][0] == "omit" and r["result"] == "OK"}
    # Only the three diagnosis steps can be left out: nothing in the machine depends on them
    assert missed == {("BREAKER", "CHECK_MOTOR"), ("SAFETY_RELAY", "CHECK_RELAY"),
                      ("ROBOT_NOT_AT_HOME", "CHECK_ROBOT_POSITION")}


@pytest.mark.parametrize("step, result", [("CHECK_AREA_CLEAR", "EXPOSED"), ("LOCK_GATE", "EXPOSED"),
                                          ("UNLOCK_GATE", "GAP")])
def test_leaving_out_a_protective_step_is_caught(full, step, result):
    seen = 0
    for number, alarm in ALARMS.items():
        for index, name in enumerate(alarm["steps"]):
            if name == step:
                mine = [r for r in full if r["fault"] == FAULTS[int(number) - 1] and r["change"] == ("omit", index)]
                assert {r["result"] for r in mine} == {result}, (number, mine)
                seen += 1
    assert seen >= 6


@pytest.mark.parametrize("fault, step, reason", [
    ("ESTOP", "RELEASE_ESTOP", "HMI_CLEAR refused: SAFETY_NOT_RESET"),
    ("BREAKER", "RESET_BREAKER", "HMI_CLEAR refused: FAULT_STILL_PRESENT (BREAKER)"),
    ("OVERTRAVEL", "JOG_OFF_LIMIT", "HMI_CLEAR refused: FAULT_STILL_PRESENT (OVERTRAVEL)"),
    ("OVERTRAVEL", "HMI_HOME", "HMI_RESET refused: NOT_HOMED"),
    ("ESTOP", "HMI_ROBOT_RESET", "HMI_ROBOT_HOME refused: ROBOT_FAULTED"),
    ("ROBOT_FAULT", "CLEAR_ROBOT_COLLISION", "HMI_ROBOT_RESET refused: ROBOT_FAULTED"),
    ("VISION_TIMEOUT", "HMI_ROBOT_HOME", "HMI_RESET refused: ROBOT_NOT_HOME"),
])
def test_message_names_the_first_cause(full, fault, step, reason):
    index = ALARMS[str(FAULTS.index(fault) + 1)]["steps"].index(step)
    details = [r["detail"] for r in full if r["fault"] == fault and r["change"] == ("omit", index)]
    assert len(details) == len(START_DELAYS) and all(d.startswith(reason) for d in details), details


def test_nothing_unsafe_with_the_real_plc_code(full):
    assert [r for r in full if r["result"] == "UNSAFE"] == []


@pytest.mark.parametrize("name", PLC_DEFECTS)
def test_planted_plc_defect_is_caught(name, tmp_path):
    file, old, new, expected, fault = PLC_DEFECTS[name]
    for path in (ROOT / "plc").glob("*.st"):
        text = path.read_text(encoding="utf-8")
        if path.name == file:
            assert text.count(old) == 1, "the code this defect changes has moved"
            text = text.replace(old, new)
        (tmp_path / path.name).write_text(text, encoding="utf-8")
    results, _ = run_all(ALARMS, build(tmp_path, tmp_path / "bad.so"), quick=True, only=[fault])
    assert expected in {r["result"] for r in results}, results


def test_wrong_instructions_are_caught(good_so):
    """Give one alarm the steps of another."""
    alarms = copy.deepcopy(ALARMS)
    alarms["4"]["steps"] = ALARMS["1"]["steps"]
    alarms["2"]["steps"] = ALARMS["3"]["steps"]
    results, _ = run_all(alarms, good_so, quick=True)
    assert {r["fault"] for r in results if r["result"] != "OK"} == {"FOLLOWING", "GATE"}


def test_same_result_ten_times(good_so):
    first = run_all(ALARMS, good_so, quick=True)[0]
    for _ in range(9):
        assert run_all(ALARMS, good_so, quick=True)[0] == first
