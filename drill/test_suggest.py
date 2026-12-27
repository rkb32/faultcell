"""Run in Linux/WSL: python3 -m pytest -q test_suggest.py. Builds the PLC unless FAULTCELL_SO names one."""
import copy
import json
import os
import shlex
import subprocess
import sys

import pytest

import drill
import suggest

ALARMS = json.loads((drill.ROOT / "alarms.json").read_text(encoding="utf-8"))
WORDS = suggest.vocabulary(ALARMS)
JAM = ALARMS["4"]["steps"]


def fake_ai(tmp_path, answer, record=None):
    """A stand-in for the user's AI command."""
    script = tmp_path / "fake_ai.py"
    script.write_text("import sys\nprompt = sys.stdin.read()\n"
                      + (f"open({str(record)!r}, 'w').write(prompt)\n" if record else "")
                      + f"print({answer!r})\n")
    return shlex.join([sys.executable, str(script)])


@pytest.mark.parametrize("step", ["OPEN_GATE", "LOCK_GATE", "UNLOCK_GATE", "CHECK_AREA_CLEAR",
                                  "CLOSE_GATE", "PRESS_RELAY_RESET"])
def test_guard_lock_and_reset_steps_cannot_be_dropped(step):
    assert step in suggest.rejection(JAM, [s for s in JAM if s != step], WORDS)


def test_guard_steps_cannot_be_reordered():
    swapped = list(JAM)
    swapped[0], swapped[1] = swapped[1], swapped[0]
    assert suggest.rejection(JAM, swapped, WORDS)


def test_inspections_and_invented_steps():
    assert "CHECK_MOTOR" in suggest.rejection(ALARMS["3"]["steps"], ALARMS["3"]["steps"][1:], WORDS)
    assert "unknown" in suggest.rejection(JAM, JAM + ["CHECK_NOTHING"], WORDS)
    assert "unknown" in suggest.rejection(JAM, JAM + ["HMI_START"], WORDS)
    assert suggest.rejection(JAM, "HMI_CLEAR", WORDS)


def test_search_never_breaks_the_rules():
    seen = 0
    for candidate in suggest.search(JAM, WORDS):
        assert suggest.rejection(JAM, candidate, WORDS) is None
        seen += 1
        if seen == 3000:
            break
    assert seen == 3000


@pytest.mark.parametrize("answer", ['{"candidates": [["HMI_CLEAR"]]}', '[["HMI_CLEAR"]]'])
def test_ai_answer_formats(tmp_path, answer):
    assert suggest.ai_candidates(fake_ai(tmp_path, answer), "p") == [["HMI_CLEAR"]]


@pytest.mark.parametrize("answer", ["sorry", "{}", '"text"'])
def test_bad_ai_answer_is_ignored(tmp_path, answer):
    assert suggest.ai_candidates(fake_ai(tmp_path, answer), "p") == []


def test_missing_ai_command_is_ignored():
    assert suggest.ai_candidates("no-such-command-here", "p") == []


def test_padded_copies_of_a_suggestion_are_not_offered():
    assert suggest.padded(["A", "A", "B"], [["A", "B"]])
    assert not suggest.padded(["B", "A"], [["A", "B"]])


# --- with the PLC ---

@pytest.fixture(scope="module")
def so(tmp_path_factory):
    if os.environ.get("FAULTCELL_SO"):
        return os.environ["FAULTCELL_SO"]
    out = tmp_path_factory.mktemp("so") / "cell.so"
    subprocess.run(["bash", str(drill.ROOT / "build.sh"), str(drill.ROOT / "plc"), str(out)],
                   check=True, capture_output=True, text=True)
    return out


def broken(number, step):
    alarms = copy.deepcopy(ALARMS)
    alarms[number]["steps"].remove(step)
    return alarms


def test_search_repairs_a_missing_step_and_everything_it_prints_passes(so):
    with suggest.Drills(broken("3", "RESET_BREAKER"), so) as drills:
        report = suggest.suggest(drills, "3", "BREAKER")
        assert report["failing"] and report["suggestions"]
        for item in report["suggestions"]:
            assert "RESET_BREAKER" in item["steps"] and "CHECK_MOTOR" in item["steps"]
            assert not any(suggest.check(drills, "3", "BREAKER", item["steps"], [None]).values())


def test_ai_lists_are_filtered_and_drilled(so, tmp_path):
    good = ALARMS["3"]["steps"]
    wrong = [s for s in good if s != "RESET_BREAKER"] + ["HMI_HOME"]   # allowed, but fails the drill
    dropped = [s for s in good if s != "CHECK_MOTOR"]                  # passes the drill, but not allowed
    command = fake_ai(tmp_path, json.dumps({"candidates": [dropped, wrong, good]}), tmp_path / "prompt.txt")
    with suggest.Drills(broken("3", "RESET_BREAKER"), so) as drills:
        report = suggest.suggest(drills, "3", "BREAKER", ai=command, limit=1)
    assert report["rejected"] == ["drops or moves CHECK_MOTOR"]
    assert [(s["source"], s["steps"]) for s in report["suggestions"]] == [("AI", good)]
    assert "RESET_BREAKER" in (tmp_path / "prompt.txt").read_text()


def test_working_alarm_gets_no_suggestion(so):
    with suggest.Drills(ALARMS, so) as drills:
        report = suggest.suggest(drills, "3", "BREAKER")
    assert report["tried"] == 0 and report["suggestions"] == [] and None not in report["failing"]


def test_cause_no_step_can_fix_gets_no_suggestion(so):
    with suggest.Drills(ALARMS, so) as drills:
        report = suggest.suggest(drills, "3", "BREAKER", ["MOTOR_SHORT"], budget=60)
    assert "MOTOR_SHORT" in report["failing"] and report["tried"] > 0 and report["suggestions"] == []


def test_command_line(so, tmp_path, capsys):
    path = tmp_path / "alarms.json"
    path.write_text(json.dumps(broken("3", "RESET_BREAKER")))
    assert suggest.main(["--so", str(so), "--alarms", str(path), "--alarm", "BREAKER", "--max", "1"]) == 0
    assert "RESET_BREAKER" in capsys.readouterr().out


@pytest.mark.parametrize("fault, number, steps", [
    # area checked before going in, not again before the safety reset
    ("FOLLOWING", "4", ["CHECK_AREA_CLEAR", *(s for s in JAM if s != "CHECK_AREA_CLEAR")]),
    ("BREAKER", "3", ["RESET_BREAKER", "CHECK_MOTOR", "HMI_CLEAR", "HMI_ROBOT_HOME"]),
])
def test_unsafe_orders_are_rejected(fault, number, steps):
    current = [s for s in ALARMS[number]["steps"] if s not in ("CHECK_AREA_CLEAR", "RESET_BREAKER")]
    assert suggest.rejection(current, steps, WORDS, fault)


@pytest.mark.parametrize("number, fault, missing", [("3", "BREAKER", "CHECK_MOTOR"),
                                                    ("7", "SAFETY_RELAY", "CHECK_RELAY"),
                                                    ("13", "ROBOT_NOT_AT_HOME", "CHECK_ROBOT_POSITION")])
def test_reset_or_repair_needs_its_check(number, fault, missing):
    steps = [s for s in ALARMS[number]["steps"] if s != missing]
    assert missing in suggest.rejection(steps, steps, WORDS, fault)


def test_written_lists_are_not_rejected():
    for number, fault in suggest.fault_names().items():
        steps = ALARMS[number]["steps"]
        assert suggest.rejection(steps, steps, WORDS, fault) is None, fault
