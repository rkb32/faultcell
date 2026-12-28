"""Tests for the bring-your-own-cell runner, on a press that shares nothing with the faultcell cell."""
import copy
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import runner  # noqa: E402

compiler = pytest.mark.skipif(not (runner.RUSTY / "plc").exists(), reason="RuSTy compiler not installed")


def press():
    return runner.load(HERE / "press/press.json")


def test_typos_are_named_before_anything_runs():
    machine = press()
    machine["steps"]["CLOSE_GUARD"] = [{"set": "Sim.xGaurdOpen", "to": False}]
    machine["alarms"]["LOW_AIR"].append("KICK_IT")
    with pytest.raises(runner.BadMachine) as error:
        runner.validate(machine)
    assert "Sim.xGaurdOpen" in str(error.value) and "KICK_IT" in str(error.value)


def base(results, fault):
    return {r["result"] for r in results if r["fault"] == fault and r["change"][0] == "none"}


@compiler
def test_press_passes_as_written(capsys):
    machine = press()
    results, names = runner.drill(machine)
    assert runner.report(results, machine, names), capsys.readouterr().out
    out = capsys.readouterr().out
    assert "matters, left out: INSERT_BLOCK exposes" in out
    assert "CHECK_AIR_GAUGE: look-only step" in out


@compiler
def test_planted_hands_in_before_block_is_caught(capsys):
    machine = copy.deepcopy(press())
    steps = machine["alarms"]["RAM_STALL"]
    steps[1], steps[2] = steps[2], steps[1]  # REMOVE_PART now comes before INSERT_BLOCK
    results, names = runner.drill(machine)
    assert not runner.report(results, machine, names)
    assert base(results, "RAM_STALL") == {"UNSAFE"}
    assert base(results, "LOW_AIR") == {"OK"}
    assert "without the safety block" in capsys.readouterr().out


@compiler
def test_planted_missing_step_is_caught(capsys):
    machine = press()
    machine["alarms"]["RAM_STALL"].remove("REMOVE_BLOCK")
    results, names = runner.drill(machine)
    assert not runner.report(results, machine, names)
    assert base(results, "RAM_STALL") == {"STUCK"}


@compiler
def test_alarm_without_a_fault_does_not_pass_silently(capsys):
    machine = press()
    del machine["faults"]["LOW_AIR"]
    results, names = runner.drill(machine, quick=True)
    assert not runner.report(results, machine, names)
    assert "LOW_AIR: NOT DRILLED" in capsys.readouterr().out


def test_wrong_alarm_fails_even_if_the_machine_restarts(capsys):
    machine = {"faults": {"JAM": {"alarm": "JAM"}}, "alarms": {"GATE": []}, "steps": {}}
    results = [{"fault": "JAM", "alarm": "GATE", "delay": 0.2, "change": ("none",), "result": "OK",
                "detail": "", "exposed": []}]
    assert not runner.report(results, machine, {0: "NONE", 1: "JAM"})
    out = capsys.readouterr().out
    assert "shown as GATE, expected JAM" in out and "FAIL" in out


def test_hold_and_unsafe_rules_need_their_condition():
    machine = press()
    machine["unsafe"].append({"name": "no condition"})
    machine["steps"]["bad"] = [{"hold": machine["alarm_tag"]}]
    with pytest.raises(runner.BadMachine, match="(?s)unsafe rule needs.*hold needs"):
        runner.validate(machine)


def test_report_survives_a_wrong_alarm_with_fewer_steps(capsys):
    machine = {"faults": {"f": {"alarm": "A"}}, "alarms": {"A": ["x", "y"], "B": ["x"]}, "steps": {"x": [1], "y": [1]}}
    row = {"fault": "f", "alarm": "B", "exposed": [], "detail": ""}
    results = [{**row, "change": ("none",), "result": "OK"}, {**row, "change": ("omit", 1), "result": "SKIPPED"}]
    assert not runner.report(results, machine, {1: "A", 2: "B"})
    assert "shown as B" in capsys.readouterr().out


def test_a_fault_without_its_fields_is_named():
    machine = press()
    machine["faults"]["half"] = {"alarm": "A"}
    with pytest.raises(runner.BadMachine, match="fault half: needs"):
        runner.validate(machine)
