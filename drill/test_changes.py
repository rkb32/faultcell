"""Run: python3 -m pytest -q test_changes.py (no PLC needed)."""
import json

import pytest

import changes

NUMBERS = {"ESTOP": "1"}
ALARMS = {"1": {"steps": ["CHECK_AREA_CLEAR", "RELEASE_ESTOP", "HMI_CLEAR"]}}


def results(alarms=ALARMS, **override):
    """A full drill of one alarm; override e.g. none='GAP', omit_RELEASE_ESTOP='OK'."""
    steps = alarms["1"]["steps"]
    cases = [(["none"], "none", "OK")]
    cases += [(["omit", i], f"omit_{s}", "GAP") for i, s in enumerate(steps)]
    cases += [(["swap", i], f"swap_{s}", "OK") for i, s in enumerate(steps[:-1])]
    return [{"fault": "ESTOP", "delay": d, "change": c, "alarm": "ESTOP", "detail": "why",
             "result": override.get(name, default)} for c, name, default in cases for d in (0.3, 1.0)]


def lines(old, new, old_alarms=ALARMS, new_alarms=ALARMS):
    return changes.compare(changes.by_name(old, old_alarms, NUMBERS), changes.by_name(new, new_alarms, NUMBERS))


def test_same_results_break_nothing():
    assert lines(results(), results()) == []


def test_listed_steps_stop_working():
    assert lines(results(), results(none="GAP")) == [
        "ESTOP: following the list stopped working, GAP: why  [2 moments]"]


def test_a_broken_list_is_reported_once():
    assert len(lines(results(), results(none="EXPOSED", swap_RELEASE_ESTOP="EXPOSED"))) == 1


def test_a_skipped_step_that_is_no_longer_caught():
    found = lines(results(), results(omit_RELEASE_ESTOP="OK"))
    assert found == ["ESTOP: leaving out RELEASE_ESTOP is no longer caught (was GAP)  [2 moments]"]


def test_newly_unsafe_swap():
    found = lines(results(), results(swap_RELEASE_ESTOP="UNSAFE"))
    assert len(found) == 1 and "swapping RELEASE_ESTOP and HMI_CLEAR is now UNSAFE" in found[0]


def test_getting_better_is_not_a_break():
    assert lines(results(none="GAP"), results()) == []


def test_edited_list_is_compared_by_step_name():
    longer = {"1": {"steps": ["HMI_HOME", *ALARMS["1"]["steps"]]}}
    assert lines(results(), results(longer), ALARMS, longer) == []


def test_alarm_no_longer_drilled():
    assert lines(results(), []) == ["ESTOP: no longer drilled  [2 moments]"]


def test_wrong_alarms_file_is_refused():
    with pytest.raises(ValueError):
        changes.by_name(results(), {"1": {"steps": ["HMI_CLEAR"]}}, NUMBERS)
    with pytest.raises(ValueError):
        changes.by_name(results(), {"1": {"steps": ALARMS["1"]["steps"] + ["HMI_HOME"]}}, NUMBERS)


@pytest.mark.parametrize("after, code", [("OK", 0), ("GAP", 1)])
def test_command_line(tmp_path, capsys, after, code):
    (tmp_path / "a.json").write_text(json.dumps(ALARMS))
    (tmp_path / "old.json").write_text(json.dumps(results()))
    (tmp_path / "new.json").write_text(json.dumps(results(none=after)))
    argv = [str(tmp_path / "old.json"), str(tmp_path / "new.json"),
            "--old-alarms", str(tmp_path / "a.json"), "--new-alarms", str(tmp_path / "a.json")]
    assert changes.main(argv) == code


def test_unreadable_input_is_not_a_pass(tmp_path):
    assert changes.main([str(tmp_path / "no.json"), str(tmp_path / "no.json")]) == 2


@pytest.mark.parametrize("step", ["CHECK_MOTOR", "LOCK_GATE", "PRESS_RELAY_RESET"])
def test_removed_protected_step_is_reported(tmp_path, capsys, step):
    old = {"1": {"steps": [step, "HMI_CLEAR"]}}
    new = {"1": {"steps": ["HMI_CLEAR"]}}
    for name, data in (("a", old), ("b", new), ("old", results(old)), ("new", results(new))):
        (tmp_path / f"{name}.json").write_text(json.dumps(data))
    argv = [str(tmp_path / "old.json"), str(tmp_path / "new.json"),
            "--old-alarms", str(tmp_path / "a.json"), "--new-alarms", str(tmp_path / "b.json")]
    assert changes.main(argv) == 1
    assert f"ESTOP: {step} was removed" in capsys.readouterr().out


def test_unsafe_to_exposed_is_a_break_only_if_the_exposure_is_new():
    worse, better = results(swap_CHECK_AREA_CLEAR="UNSAFE"), results(swap_CHECK_AREA_CLEAR="EXPOSED")
    assert len(lines(worse, better)) == 1  # nothing says the old run was exposed
    assert len(lines(better, worse)) == 1
    for r in worse:
        r["exposed"] = r["result"] == "UNSAFE"
    assert lines(worse, better) == []


def test_new_exposure_under_an_unchanged_result_is_a_break():
    old, new = results(swap_CHECK_AREA_CLEAR="UNSAFE"), results(swap_CHECK_AREA_CLEAR="UNSAFE")
    for r in old + new:
        r["exposed"] = False
    assert lines(old, new) == []
    for r in new:
        r["exposed"] = r["result"] == "UNSAFE"
    assert len(lines(old, new)) == 1
    assert lines(new, new) == []


def test_an_old_file_without_the_field_still_shows_a_new_exposure():
    old, new = results(swap_CHECK_AREA_CLEAR="UNSAFE"), results(swap_CHECK_AREA_CLEAR="UNSAFE")
    for r in new:
        r["exposed"] = r["result"] == "UNSAFE"
    assert len(lines(old, new)) == 1


def test_a_new_exposure_does_not_hide_a_changed_screen():
    old, new = results(none="UNSAFE"), results(none="UNSAFE")
    for r in new:
        if r["change"] == ["none"]:
            r["exposed"], r["alarm"] = True, "GUARD"
    out = lines(old, new)
    assert len(out) == 2
    assert any("screen now shows" in x for x in out) and any("exposes a person" in x for x in out)
