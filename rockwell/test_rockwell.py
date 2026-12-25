import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import sim  # noqa: E402
import to_l5x  # noqa: E402

L5X = to_l5x.OUT.read_text(encoding="utf-8")
BLOCK, NAMES, RUNGS = to_l5x.ladder.parse(to_l5x.ladder.SOURCE.read_text(encoding="utf-8"))
INS = [n for n, _ in NAMES["in"]]
COILS = [c for _, _, c in RUNGS]


def test_file_matches_the_rungs():
    assert L5X == to_l5x.build(), "run python rockwell/to_l5x.py again"


def test_every_rung_tag_and_comment_is_in_the_file():
    tags, timers, rungs, run_false = sim.read_l5x(L5X)      # also proves the XML is well formed
    assert list(tags) == ["EnableIn", "EnableOut"] + INS + [n for n, _ in NAMES["out"] + NAMES["var"]]
    assert [c for c, _ in rungs["Logic"]][1:] == [title for title, _, _ in RUNGS]
    assert timers["fbStuck"]["PRE"] == 3000 and "MOV(3000,fbStuck.PRE)" in rungs["Logic"][0][1]
    assert run_false


def test_all_inputs_from_every_state():
    assert sim.every_input(L5X) == (8 * 4 * 2 ** len(INS), None)


def test_long_random_run_with_finished_timers():
    steps, finished, difference = sim.random_run(L5X, seed=7)
    assert steps == 30000 and finished > 20 and difference is None


def test_every_planted_error_is_caught():
    names, missed = [], []
    for name, changed in sim.mutants(sim.read_l5x(L5X)[2]):
        names.append(name)
        if not (sim.every_input(L5X, lambda r: changed)[1] or sim.random_run(L5X, change=lambda r: changed)[2]):
            missed.append(name)
    assert not missed
    for kind in ("swap", "drop leg", "preset"):
        assert any(kind in n for n in names)


def test_stuck_button_time():
    logix, tree = sim.Logix(L5X), sim.Tree()
    on = []
    for machine in (logix, tree):
        scans = 0
        while not machine.tags["xBtnStuck"]:
            machine.scan({"xResetBtn": True})
            scans += 1
            assert scans < 400
        on.append(scans)
        machine.scan({"xResetBtn": False})
        assert not machine.tags["xBtnStuck"]
    assert abs(on[0] - on[1]) <= 1 and abs(on[0] * sim.SCAN_MS - 3000) <= sim.SCAN_MS


def running(logix):
    """Machine running with a horn that nobody acknowledged."""
    healthy = dict.fromkeys(INS, False) | {n: True for n in ("xEStopOk", "xGateClosed", "xRelayOn", "xBreakerOk",
                                                             "xExecute", "xRobotHome", "xAxisAtPick")}
    logix.scan(healthy | {"xFault": True})
    logix.scan(healthy)
    assert logix.tags["xHorn"] and logix.tags["xAxisPermit"]
    return healthy


def test_power_up_clears_the_horn_seal_in():
    logix = sim.Logix(L5X)
    running(logix)
    logix.prescan()
    assert not any(logix.tags[c] for c in COILS)


def test_fault_already_there_at_power_up_sounds_the_horn():
    logix, tree = sim.Logix(L5X), sim.Tree()        # TwinCAT also starts with every variable FALSE
    logix.prescan()
    for machine in (logix, tree):
        machine.scan({"xFault": True})
        assert machine.tags["xHorn"]


def test_block_not_called_drops_every_permit():
    logix = sim.Logix(L5X)
    running(logix)
    logix.scan({}, enable=False)
    assert not any(logix.tags[c] for c in COILS)


def test_without_enable_in_false_a_permit_would_stay_on():
    logix = sim.Logix(L5X)
    running(logix)
    logix.run_false = False
    logix.scan({}, enable=False)
    assert logix.tags["xAxisPermit"]                # the danger the EnableInFalse routine removes


@pytest.mark.parametrize("text", ["XIC(a)OTE(b)", "[XIC(a),XIC(b)OTE(c);", "XIC(a)OTE b;", "XIC(a)]OTE(b);"])
def test_broken_text_is_refused(text):
    with pytest.raises(ValueError):
        sim.parse_text(text)


def test_undeclared_tag_is_refused():
    with pytest.raises(ValueError):
        sim.Logix(L5X, lambda r: r | {"Logic": [("", "XIC(EnableIn)OTE(xNotThere);")]}).scan({})
