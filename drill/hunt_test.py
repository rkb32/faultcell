"""The hunt experiment's parts, with a fake model. Run in Linux/WSL: python3 -m pytest -q hunt_test.py"""
import json
from pathlib import Path

import pytest

import hunt


def test_fake_model_answer_is_read_once(tmp_path):
    calls = []

    def fake(text, work):
        calls.append(text)
        return 'Sure:\n```json\n[[["startup"], ["fault", "xJam"]], [["nonsense"]]]\n```'

    first = hunt.model_scenarios(tmp_path, ask=fake)
    assert first == hunt.model_scenarios(tmp_path, ask=fake) and len(calls) == 1
    assert [hunt.valid(s) for s in first] == [True, False]
    assert "FUNCTION_BLOCK FB_Cell" in calls[0]


def test_generated_scenarios_fit_the_shared_vocabulary():
    for scenarios in (hunt.random_scenarios(), hunt.systematic_scenarios()):
        assert len(scenarios) == hunt.N_SCEN and all(hunt.valid(s) for s in scenarios)
    assert hunt.random_scenarios() == hunt.random_scenarios()


def test_mutants_leave_comments_and_declarations_alone():
    text = "VAR x : BOOL := TRUE; END_VAR\n(* a AND b *)\nx := a AND b;\n"
    assert {hunt.mutate(text, c).splitlines()[2] for c in hunt.candidates(text)} == {"x := a OR b;", ""}


def test_pass_rule():
    assert hunt.verdict({"A": 5, "B": 2, "C": 1}, {"A": 0, "B": 0, "C": 1})
    assert not hunt.verdict({"A": 5, "B": 3, "C": 1}, {"A": 0, "B": 0, "C": 0})
    assert not hunt.verdict({"A": 9, "B": 0, "C": 0}, {"A": 1, "B": 0, "C": 1})


@pytest.mark.skipif(not (Path.home() / "faultcell-tools/cell.so").exists(), reason="needs the RuSTy build")
def test_oracle_passes_the_original(tmp_path):
    hunt.make_copy(tmp_path, (hunt.ROOT / "plc/control.st").read_text(encoding="utf-8"))
    assert hunt.build(tmp_path)
    assert hunt.play_all(tmp_path / "cell.so", [[["startup"]]]) == [""]
