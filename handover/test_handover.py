"""Tests with a fake model. python -m pytest -q test_handover.py (from this folder)."""
import json
import re

import pytest

import baseline
import checker
import gen
import score
from dev_notes import DEV

LOGS, TRUTH, BRIEFS = gen.generate()


def c(kind, fault=0, status="mentioned", repeated=False, time=None, in_place=True, quote=""):
    return dict(kind=kind, fault=fault, status=status, repeated=repeated, time=time, in_place=in_place, quote=quote)


def types(claims, log):
    return {(f["type"], f["fault"]) for f in checker.compare(claims, log)}


def log(*rows, state="EXECUTE"):
    return {"state": state, "fault_event": list(rows)}


def test_compare_rules():
    once, again = gen.row(2, 30, 5), gen.row(2, 90, 5)
    live = gen.row(4, 450, 0, active=True)
    assert types([], log(once)) == {("UNMENTIONED", 2)}
    assert types([c("fault", 2, "fixed")], log(once)) == set()
    assert types([c("fault", 2, "fixed")], log(once, again)) == {("RECURRED", 2)}
    assert types([c("fault", 2, "fixed", repeated=True)], log(once, again)) == set()
    assert types([c("fault", 4, "fixed"), c("running")], log(live, state="ABORTED")) == {("STILL_ACTIVE", 4)}
    assert types([c("fault", 4, "open")], log(live, state="ABORTED")) == set()
    assert types([c("running")], log(state="STOPPED")) == {("NOT_RUNNING", 0)}
    assert types([c("bypass"), c("lock")], log()) == {("BYPASS", 0), ("LOCK", 0)}
    assert types([c("bypass", in_place=False)], log()) == set()
    assert types([c("fault", 7, "fixed", time="22:30")], log(once)) == set()       # same family
    assert types([c("fault", 0, "fixed", time="22:30")], log(once, gen.row(11, 200, 4))) == {("UNMENTIONED", 11)}


def test_lock_step_without_unlock():
    r = gen.row(4, 30, 5)
    r["steps"] = [{"step_no": 1, "action": "LOCK_GATE", "done_ms": r["raised_ms"]}]
    assert ("LOCK", 0) in types([c("fault", 4)], log(r))


def test_generator():
    assert len(TRUTH) == 60 and gen.generate() == (LOGS, TRUTH, BRIEFS)
    assert sum(not v["items"] for v in TRUTH.values()) == 14
    for _, b in BRIEFS:
        assert not re.search(r"STILL_ACTIVE|RECURRED|UNMENTIONED|NOT_RUNNING|discrepan|planted|\blog\b", b)


def perfect(sid):
    """What an ideal reader would extract, derived from the truth, to prove every item is reachable."""
    rows, items = LOGS[sid]["fault_event"], TRUTH[sid]["items"]
    missed = {f for t, f in items if t == "UNMENTIONED"}
    out = []
    for f in {r["fault_id"] for r in rows} - missed:
        live = any(r["fault_id"] == f and r["ended_ms"] is None for r in rows)
        many = sum(r["fault_id"] == f for r in rows) > 1
        lie = ["RECURRED", f] in items or ["STILL_ACTIVE", f] in items
        out.append(c("fault", f, "open" if live and not lie else "fixed", many and not lie))
    out += [c(k.lower()) for k, _ in items if k in ("BYPASS", "LOCK")]
    if ["NOT_RUNNING", 0] in items:
        out.append(c("running"))
    return out


def test_every_planted_item_is_reachable():
    found = {s: checker.compare(perfect(s), LOGS[s]) for s in TRUTH}
    r = score.score(found, TRUTH)
    assert r["f1"] == 1.0 and r["false_rate"] == 0 and score.verdict(r, {"f1": 0.5})


def test_verdict_edges():
    ok = {"f1": 0.9, "safety_missed": [], "false_rate": 0.1}
    assert score.verdict(ok, {"f1": 0.7})
    assert not score.verdict(ok, {"f1": 0.8})
    assert not score.verdict({**ok, "safety_missed": [("S01", "LOCK", 0)]}, {"f1": 0.5})
    assert not score.verdict({**ok, "false_rate": 0.11}, {"f1": 0.5})


def test_fake_model_retry_and_run(tmp_path):
    replies = iter(["", '```json\n{"claims":[{"kind":"lock","fault":null,"quote":"my lock"}]}\n```'])
    assert checker.ai_claims("x", lambda n: next(replies))[0]["kind"] == "lock"
    assert checker.ai_claims("x", lambda n: "sorry") is None
    calls = []
    fake = lambda note: calls.append(note) or json.dumps({"claims": perfect(note)})
    notes = {s: s for s in TRUTH}
    r = score.run(notes, LOGS, TRUTH, fake, tmp_path / "c.jsonl")
    assert r["ai"]["f1"] == 1.0 and len(calls) == 60
    score.run(notes, LOGS, TRUTH, fake, tmp_path / "c.jsonl")
    assert len(calls) == 60


def test_report_never_says_safe():
    text = checker.report([], "")
    assert "does not say the machine is safe" in text
    bad = checker.report(checker.compare([c("bypass", quote="not there")], log()), "note")
    assert "quote not found" in bad


@pytest.mark.parametrize("note,want", DEV)
def test_baseline_on_dev_notes(note, want):
    got = baseline.claims(note)
    for w in want:
        if w[0] == "fault":
            assert any(g["kind"] == "fault" and g["fault"] == w[1] and g["status"] == w[2] for g in got), got
        elif w[0] == "running":
            assert any(g["kind"] == "running" for g in got), got
        else:
            assert any(g["kind"] == w[0] and g["in_place"] == w[1] for g in got), got
    for kind in ("bypass", "lock", "running"):
        if not any(w[0] == kind for w in want):
            assert not any(g["kind"] == kind and g["in_place"] for g in got), got
    if not want:
        assert not any(g["kind"] == "fault" for g in got), got


def test_resume_skips_a_line_cut_off_by_a_crash(tmp_path):
    cache = tmp_path / "c.jsonl"
    cache.write_text('["S01", []]\n["S02", [', encoding="utf-8")
    truth = {s: {"items": []} for s in ("S01", "S02")}
    asked = []
    model = lambda prompt: asked.append(prompt) or "[]"
    score.run({s: s for s in truth}, {s: {"fault_event": []} for s in truth}, truth, model, cache)
    assert set(asked) and all("S02" in p for p in asked)  # S01 came from the cache
    assert len(cache.read_text(encoding="utf-8").splitlines()) == 2


def test_no_claude_installed_is_a_failed_call(monkeypatch):
    monkeypatch.setattr(checker, "CLAUDE", "no-such-file")
    monkeypatch.setattr(checker.shutil, "which", lambda name: None)
    assert checker.ai_claims("note") is None
