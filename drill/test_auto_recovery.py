"""Which HMI buttons could be automated: the sequence builder, the verdict rules, and two alarms on the simulated PLC."""
import json
import shutil
from pathlib import Path

import pytest

import auto_recovery as ar

SO = Path.home() / "faultcell-tools" / "cell.so"
ROOT = Path(__file__).resolve().parent.parent


def row(button, result="OK", hidden=0, cause=None):
    return {"fault": "F", "cause": cause, "button": button, "result": result, "detail": "d", "hidden": hidden}


def test_button_is_tried_after_the_fault_and_each_step_until_its_place():
    assert ar.automate(["A", "B", "HMI_CLEAR", "C"], "HMI_CLEAR") == [
        "HMI_CLEAR", "A", "HMI_CLEAR", "B", "HMI_CLEAR", "HMI_CLEAR", "C"]


def test_only_hmi_recovery_buttons_are_candidates():
    assert all(step.startswith("HMI_") for step in ar.CANDIDATES)
    assert not {"HMI_RESET", "HMI_START"} & set(ar.CANDIDATES)


@pytest.mark.parametrize("button, extra, verdict", [
    ("HMI_CLEAR", {}, "REVIEW"),
    ("HMI_CLEAR", {"hidden": 2}, "NO"),
    ("HMI_CLEAR", {"result": "GAP"}, "NO"),
    ("HMI_HOME", {}, "KEEP MANUAL"),
    ("HMI_HOME", {"result": "UNSAFE"}, "NO"),
])
def test_verdicts(button, extra, verdict):
    assert ar.verdicts([row(None), row(button, **extra)])[0][0][2] == verdict


def test_a_cause_the_steps_cannot_fix_is_left_out_unless_dangerous():
    base = [row(None), row(None, "GAP", cause="X"), row("HMI_CLEAR")]
    assert ar.verdicts(base + [row("HMI_CLEAR", "GAP", cause="X")])[0][0][2] == "REVIEW"
    assert ar.verdicts(base + [row("HMI_CLEAR", "EXPOSED", cause="X")])[0][0][2] == "NO"


@pytest.mark.skipif(not SO.exists(), reason="needs the RuSTy build (build.sh)")
def test_simulated_estop_and_camera(tmp_path):
    so = tmp_path / "cell.so"
    shutil.copy(SO, so)
    alarms = json.loads((ROOT / "alarms.json").read_text(encoding="utf-8"))
    results = ar.run_all(alarms, so, delays=(1.0,), only={"ESTOP", "VISION_TIMEOUT"})
    got = {(fault, button): verdict for fault, button, verdict, _ in ar.verdicts(results)[0]}
    assert got["ESTOP", "HMI_CLEAR"] == "REVIEW"   # the PLC refuses it until the safety relay is reset
    assert got["VISION_TIMEOUT", "HMI_CLEAR"] == "NO"   # accepted before the camera is restarted
    assert got["ESTOP", "HMI_ROBOT_HOME"] == "KEEP MANUAL"
