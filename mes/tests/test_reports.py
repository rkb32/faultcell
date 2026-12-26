"""Every report number against the independent calculation, on three seeded days."""
import pytest

import db
from independent import recompute
from simshift import T0, script, simulate

NUMBERS = ["planned_ms", "unknown_ms", "run_ms", "total", "good", "first_good", "missing"]
RATIOS = ["availability", "performance", "quality", "first_pass_yield", "oee"]


def check_reports(c, truth):
    want = recompute(truth)
    rows = {r["name"]: r for r in c.execute("SELECT * FROM v_shift_oee")}
    assert set(rows) == set(want["shift"])
    for name, w in want["shift"].items():
        assert {k: rows[name][k] for k in NUMBERS} == {k: w[k] for k in NUMBERS}, name
        for k in RATIOS:
            assert rows[name][k] == (None if w[k] is None else pytest.approx(w[k], rel=1e-12)), (name, k)
        got = c.execute("SELECT * FROM v_pareto WHERE shift_id = ? ORDER BY down_ms DESC, fault_id",
                        (rows[name]["shift_id"],)).fetchall()
        assert {r["fault_id"]: (r["down_ms"], r["events"]) for r in got} == want["pareto"][name], name
        total, so_far = sum(v[0] for v in want["pareto"][name].values()), 0
        for r in got:
            so_far += r["down_ms"]
            assert r["share"] == pytest.approx(r["down_ms"] / total) and r["cumulative"] == pytest.approx(so_far / total)
    hours = {((r["hour_ms"] // 1000 - T0) // 3600, r["fault_id"]): r["down_ms"] // 1000
             for r in c.execute("SELECT * FROM v_down_hour")}
    assert hours == dict(want["hours"])
    got = {r["fault_id"]: r for r in c.execute("SELECT * FROM v_mttr")}
    for f in {x[0] for x in want["faults"]}:
        times = want["mttr"][f]
        assert got[f]["recovered"] == len(times)
        assert got[f]["mttr_ms"] == (pytest.approx(sum(times) / len(times)) if times else None)
        assert got[f]["worst_ms"] == (max(times) if times else None)
        assert got[f]["superseded"] == sum(1 for x in want["faults"] if x[0] == f and x[3] == "SUPERSEDED")
    assert sum(r["not_seen"] + r["still_open"] for r in got.values()) == 0
    return want


@pytest.fixture(scope="module", params=[1, 2, 3])
def day(request, tmp_path_factory):
    d = tmp_path_factory.mktemp(f"day{request.param}")
    c, truth = simulate(d / "mes.db", request.param, report_dir=d / "reports")
    yield c, truth, d
    c.close()


def test_all_numbers_match(day):
    check_reports(day[0], day[1])


def test_the_day_contains_the_hard_cases(day):
    c, truth, _ = day
    h = {(r["hour_ms"] // 1000 - T0) // 3600: r["down_ms"] for r in c.execute("SELECT * FROM v_down_hour WHERE fault_id = 2")}
    assert h[0] >= 600000 and h[1] >= 600000            # gate fault on both sides of 23:00
    h = {(r["hour_ms"] // 1000 - T0) // 3600: r["down_ms"] for r in c.execute("SELECT * FROM v_down_hour WHERE fault_id = 8")}
    assert h[1] >= 600000 and h[2] >= 1500000           # robot fault on both sides of midnight
    s = {r["name"]: r for r in c.execute("SELECT * FROM v_shift_oee")}
    assert s["A"]["missing"] > 10 and s["A"]["unknown_ms"] == 361000
    assert s["B"]["total"] == 0 and s["B"]["run_ms"] > 0 and s["B"]["quality"] is None and s["B"]["oee"] == 0
    assert s["C"]["oee"] is None and s["C"]["availability"] is None


def test_state_history_has_no_hole_and_no_overlap(day):
    rows = day[0].execute("SELECT * FROM state_history ORDER BY seq").fetchall()
    assert all(a["ended_ms"] == b["started_ms"] and a["state"] != b["state"] for a, b in zip(rows, rows[1:]))
    assert rows[0]["started_ms"] == T0 * 1000 and rows[-1]["ended_ms"] is None


def test_trace_of_every_part(day):
    c, truth, d = day
    want = recompute(truth)
    parts, got = want["parts"], {}
    for r in c.execute("SELECT * FROM v_trace ORDER BY t_ms, rank"):
        got.setdefault(int(r["serial"][-7:]), []).append((r["what"], r["detail"]))
    assert set(got) == set(parts)
    names = {r["fault_id"]: r["name"] for r in c.execute("SELECT * FROM fault_def")}
    with_fault = 0
    for n, p in parts.items():
        start = parts[n - 1]["t"] if n - 1 in parts else p["t"] - p["cycle"]
        faults = [names[f] for f, a, b, _ in want["faults"] if a < p["t"] and b > start]
        with_fault += bool(faults)
        assert [x[1] for x in got[n] if x[0] == "FAULT"] == faults, n
        ends = [x[1] for x in got[n] if x[0] == "TEST_END"]
        assert ends == [f"attempt {i} {v}" for i, v in enumerate(truth["tests"].get(n, []), 1)], n
        assert sum(x[0] == "MADE" for x in got[n]) == 1
    assert with_fault > 5
    assert len(list((d / "reports").glob("*.json"))) == len(truth["tests"]) > 100
    assert c.execute("SELECT COUNT(*) FROM rejected_event").fetchone()[0] == 0


def test_orders_after_the_day(day):
    o = {r["order_no"]: r for r in day[0].execute("SELECT * FROM v_order")}
    assert (o["WO-1"]["status"], o["WO-1"]["good"]) == ("CLOSED", 400)
    assert o["WO-2"]["status"] == "ACTIVE" and o["WO-2"]["good"] > 0


def test_every_fault_happens(day):
    got = {r[0] for r in day[0].execute("SELECT DISTINCT fault_id FROM fault_event")}
    assert got == set(range(1, 15))         # E_Fault in plc/types.st
    for seed in range(100):
        assert {ch.get("Hmi.nFirstOut") for _, ch in script(seed)[0]} >= set(range(1, 15)), seed
