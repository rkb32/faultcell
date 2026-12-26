"""Tests for the generated Ignition files. Most of them plant an error and expect check.py to find it."""
import copy
import html
import json
import re
import shutil
import subprocess
import types

import pytest

import build
import check

CHROME = next((p for p in (r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                           shutil.which("google-chrome"), shutil.which("chromium")) if p and shutil.which(p)), None)


@pytest.fixture()
def good():
    return copy.deepcopy(check.load())


def button(data, view, name):
    return next(c for c in check.components(data["views"][view]) if c["meta"]["name"] == name)


def expect(data, text):
    problems = check.check(data)
    assert any(text in p for p in problems), problems


def test_generated_files_have_no_problems(good):
    assert check.check(good) == []


def test_files_on_disk_match_the_plc_source():
    enums, tags, const, faults, panel = build.load()
    assert json.loads((build.HERE / "tags.json").read_text(encoding="utf-8")) == build.make_tags(tags, faults, panel, enums)
    assert build.priority_table(faults) in (build.HERE / "README.md").read_text(encoding="utf-8")


# ---- planted errors ----
def test_finds_a_deleted_tag(good):
    folder = next(f for f in good["tags"]["tags"] if f["name"] == "AxisSts")
    folder["tags"] = [t for t in folder["tags"] if t["name"] != "rPos"]
    expect(good, "no tag for AxisSts.rPos")
    expect(good, "uses missing tag AxisSts/rPos")


def test_finds_a_new_plc_field_without_a_tag(good):
    good["types"] = good["types"].replace("xEStopOk", "xNewInput : BOOL;\n    xEStopOk", 1)
    expect(good, "no tag for Di.xNewInput")


def test_finds_swapped_recovery_steps(good):
    alarm = check.flat(good["tags"])["Hmi/nFirstOut"]["alarms"][3]
    steps = alarm["recoverySteps"].split(",")
    alarm["recoverySteps"] = ",".join([steps[1], steps[0]] + steps[2:])
    expect(good, "does not match alarms.json")


def test_finds_a_missing_and_a_double_alarm(good):
    alarms = check.flat(good["tags"])["Hmi/nFirstOut"]["alarms"]
    alarms[0] = copy.deepcopy(alarms[1])
    expect(good, "has 0 alarms")
    expect(good, "has 2 alarms")


def test_finds_a_missing_recovery_alarm(good):
    check.flat(good["tags"])["Recovery/nFault"]["alarms"].pop()
    expect(good, "one low-priority alarm per fault")


def test_finds_a_writable_status_tag(good):
    check.flat(good["tags"])["Hmi/nState"]["readOnly"] = False
    expect(good, "Hmi/nState must be read only")


def test_finds_a_button_that_works_in_a_wrong_state(good):
    gate = button(good, "Recovery", "xCmdStart")["propConfig"]["props.enabled"]["binding"]["config"]
    gate["expression"] = gate["expression"].replace("= 4", "= 2")
    expect(good, "xCmdStart works in ['STOPPED']")


def test_finds_a_button_without_a_gate(good):
    del button(good, "Overview", "xCmdStop")["propConfig"]["props.enabled"]
    expect(good, "can be pressed in every state")


def test_finds_a_changed_rule_in_the_spec(good):
    good["spec"] = good["spec"].replace("| Start | IDLE |", "| Start | STOPPED |")
    expect(good, "SPEC.md accepts it in ['STOPPED']")


def test_finds_a_jog_button_that_does_not_let_go(good):
    del button(good, "Manual", "xJogPos")["events"]["dom"]["onMouseLeave"]
    expect(good, "keeps moving after dom.onMouseLeave")


def test_finds_a_script_that_writes_something_else(good):
    event = button(good, "Overview", "xCmdStart")["events"]["component"]["onActionPerformed"]
    event["config"]["script"] = '\tfaultcell.command("nState")'
    expect(good, "runs an unexpected script")


# ---- the script library, run with a stand-in for Ignition's system functions ----
def library(tags):
    written = []
    tag = types.SimpleNamespace(
        getConfiguration=lambda path, recursive: [check.flat(tags)[path.split("faultcell/")[1]]],
        writeBlocking=lambda paths, values: written.append((paths, values)))
    code = (build.HERE / "project" / "ignition" / "script-python" / "faultcell" / "code.py").read_text(encoding="utf-8")
    space = {"system": types.SimpleNamespace(tag=tag)}
    exec(compile(code, "code.py", "exec"), space)
    return space, written


def test_shown_steps_come_from_alarms_json(good):
    space, _ = library(good["tags"])
    for number, fault in good["alarms"].items():
        rows = space["steps"](int(number))
        assert [r["code"] for r in rows] == fault["steps"] + build.LAST_STEPS
        assert [r["text"] for r in rows] == [build.STEPS[r["code"]][0] for r in rows]
    assert space["steps"](0) == []
    assert "Call maintenance" in space["steps"](99)[0]["text"]


def test_home_is_listed_when_the_axis_lost_its_position(good):
    space, _ = library(good["tags"])
    for number, fault in good["alarms"].items():
        codes = [r["code"] for r in space["steps"](int(number), True)]
        own = fault["steps"] if "HMI_HOME" in fault["steps"] else fault["steps"] + ["HMI_HOME"]
        assert codes == own + build.LAST_STEPS
        assert codes.count("HMI_HOME") == 1


def test_library_writes_only_command_bits(good):
    space, written = library(good["tags"])
    space["command"]("xCmdReset")
    space["jog"]("xJogPos", False)
    assert written == [(["[default]faultcell/Hmi/xCmdReset"], [True]), (["[default]faultcell/Hmi/xJogPos"], [False])]
    for call in (lambda: space["command"]("nState"), lambda: space["jog"]("xCmdStart", True)):
        with pytest.raises(ValueError):
            call()


def test_recovery_times_join_the_active_and_clear_rows(good):
    """With a stand-in journal: what the real one returns has not been seen yet."""
    space, _ = library(good["tags"])

    def event(id_, name, active=None, cleared=None):
        data = lambda ms: None if ms is None else types.SimpleNamespace(getTimestamp=lambda: ms)
        return types.SimpleNamespace(getId=lambda: id_, getName=lambda: name, getActiveData=lambda: data(active),
                                     getClearedData=lambda: data(cleared))
    asked = {}
    space["system"].alarm = types.SimpleNamespace(queryJournal=lambda **kw: asked.update(kw) or [
        event("b", "still open", active=90000), event("a", "done", active=1000), event("a", "done", cleared=43500),
        event("c", "began before the window", cleared=5000)])
    space["system"].date = types.SimpleNamespace(now=lambda: 100000, addHours=lambda t, h: t + h * 3600000,
                                                 fromMillis=lambda ms: ms)
    assert space["recovery_times"]() == [{"alarm": "done", "started": 1000, "seconds": 42.5},
                                         {"alarm": "still open", "started": 90000, "seconds": None}]
    assert asked["journalName"] == build.JOURNAL and asked["source"] == ["*faultcell/Recovery/nFault*"]


@pytest.mark.parametrize("stale_reads, released_after", [(5, 20), (0, 20)])
def test_jog_keeps_counting_while_held_even_if_the_tag_lags(good, monkeypatch, stale_reads, released_after):
    """Found on the real screen: the tag still read False just after the press, so no sign of life was ever sent."""
    monkeypatch.setattr("time.sleep", lambda seconds: None)
    space, written = library(good["tags"])
    reads = []

    def read(paths):
        value = 100
        if not paths[0].endswith("nJogBeat"):
            reads.append(1)
            value = stale_reads == 0 and len(reads) < 10
            if stale_reads:
                value = len(reads) < released_after
        return [types.SimpleNamespace(value=value)]

    space["system"].tag.readBlocking = read
    space["beat"]("xJogPos")
    counts = [values[0] for _, values in written]
    assert counts[:8] == list(range(101, 109))  # a new number each time, from the first moment
    assert len(counts) < 40  # and it ends once the button reads released


@pytest.mark.skipif(not CHROME, reason="no Chrome to draw the preview")
def test_preview_draws_every_screen_for_every_fault(tmp_path):
    page = (build.HERE / "preview.html").as_uri() + "?all"
    out = subprocess.run([CHROME, "--headless=new", "--disable-gpu", f"--user-data-dir={tmp_path}", "--window-size=1200,980",
                          "--dump-dom", page], capture_output=True, text=True, encoding="utf-8", timeout=60).stdout
    assert int(re.search(r'data-screens="(\d+)"', out)[1]) == 5 * (1 + len(check.load()["alarms"]))
    assert json.loads(html.unescape(re.search(r'data-problems="([^"]*)"', out)[1])) == []
