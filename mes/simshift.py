"""A seeded simulated day for the reports, and the list of what really happened.

Shift A 22:00-06:00: production with faults, a break, and six minutes without a PLC connection.
Shift B 06:00-14:00: a fault ends, then the machine stands still. Nothing is made.
Shift C 14:00-22:00: the recorder is switched off.
Run: python simshift.py [seed]
"""
import os
import random
import sys
import tempfile

import db
import orders
from recorder import Recorder
from station import Station

T0 = 1768514400         # 2026-01-15 22:00:00 UTC
SHIFTS = {"A": (0, 28800), "B": (28800, 57600), "C": (57600, 86400)}
BREAK = (14400, 16200)          # 02:00-02:30
LOST = (19800, 20160)           # 03:30-03:36
OFF, ON = 57600, 86400          # recorder stopped, recorder started again
CHANGE = 12000                  # second work order starts
TYPES = {101: 10000, 102: 11000}
# start second, second it runs again, fault
FIXED = [(3000, 4200, 2),       # 22:50-23:10, crosses an hour
         (6600, 8700, 8),       # 23:50-00:25, crosses midnight
         (28200, 29100, 1)]     # 05:50-06:05, crosses the shift change
KEEP_FREE = [(2900, 4300), (6500, 8800), (10700, 11200), (14300, 17300), (19700, 20300), (28000, 86400)]


def fault(ev, start, run, f, supersedes=False):
    ev += [(start, {"Hmi.nState": 8, "Hmi.nFirstOut": f}), (start + 1, {"Hmi.nState": 9}),
           (run - 4, {"Hmi.nState": 1, "Hmi.nFirstOut": 0}), (run - 3, {"Hmi.nState": 2}),
           (run - 2, {"Hmi.nState": 15}), (run - 1, {"Hmi.nState": 4}), (run, {"Hmi.nState": 6})]


def script(seed):
    """Everything the machine does, as (second, changed tags), and the parts it makes."""
    rng = random.Random(seed)
    ev = [(0, {"Hmi.nState": 6, "Hmi.nFirstOut": 0})]
    for f in FIXED:
        fault(ev, *f)
    # One fault takes over from another before the machine ran again
    ev += [(10800, {"Hmi.nState": 8, "Hmi.nFirstOut": 4}), (10801, {"Hmi.nState": 9}),
           (10860, {"Hmi.nState": 1, "Hmi.nFirstOut": 0}), (10861, {"Hmi.nState": 2})]
    ev += [(10870, {"Hmi.nState": 8, "Hmi.nFirstOut": 12}), (10871, {"Hmi.nState": 9}),
           (10880, {"Hmi.nState": 1, "Hmi.nFirstOut": 0}), (10881, {"Hmi.nState": 2})]
    fault(ev, 10890, 11060, 6)
    ev += [(14400, {"Hmi.nState": 7}), (14401, {"Hmi.nState": 2})]
    fault(ev, 15600, 17100, 3)          # starts inside the break, ends after it
    ev += [(29110, {"Hmi.nState": 7}), (29111, {"Hmi.nState": 2})]
    # the faults not staged above, each placed at least once. A second generator, so times and parts stay as before
    rare = [5, 7, 9, 10, 11, 13, 14]
    random.Random(f"faults {seed}").shuffle(rare)
    slot = 600
    while slot < 28000:
        dur = rng.randint(30, 600)
        if all(slot + dur + 10 < a or slot - 10 > b for a, b in KEEP_FREE):
            f = rng.randint(1, 12)
            fault(ev, slot, slot + dur, rare.pop() if rare else f)
            slot += dur
        slot += rng.randint(700, 2000)
    ev.sort(key=lambda e: e[0])
    parts, tags, i, state, progress, need = [], {}, 0, 0, 0, rng.randint(10, 14)
    for t in range(OFF):
        while i < len(ev) and ev[i][0] <= t:
            state = ev[i][1].get("Hmi.nState", state)
            i += 1
        progress = progress + (state == 6) if t < FIXED[-1][0] else 0      # nothing is made after the last fault
        if progress >= need and state == 6:
            r = rng.random()
            code = 101 if t < CHANGE else 102
            if rng.random() < 0.01:
                code = 999 if rng.random() < 0.3 else 203 - code
            parts.append({"t": t, "n": len(parts) + 1, "code": code, "cycle": float(progress),
                          "result": 1 if r < 0.94 else 2 if r < 0.98 else 3})
            progress, need = 0, rng.randint(10, 14)
    return ev, parts


def setup(path, schema=db.SCHEMA, reports=db.REPORTS):
    c = db.create(path, schema, reports)
    c.executemany("INSERT INTO part_type VALUES (?, ?, ?)", [(k, f"pallet {k}", v) for k, v in TYPES.items()])
    c.executemany("INSERT INTO operator VALUES (?, ?)", [(1, "OP-001"), (2, "OP-002")])
    for i, code in enumerate(TYPES, 1):
        c.execute("INSERT INTO test_spec VALUES (?, ?, 1, 2)", (i, code))
        c.executemany("INSERT INTO test_limit VALUES (?, ?, ?, ?, ?, ?)", [
            (i, 1, "insulation", "MOhm", 100.0, None), (i, 2, "leak", "Pa/s", None, 5.0),
            (i, 3, "torque", "Nm", 4.5, 5.5)])
    return c


def simulate(path, seed=1, reports=db.REPORTS, recorder=Recorder, report_dir=None):
    ev, parts = script(seed)
    c = setup(path, reports=reports)
    c.execute("PRAGMA synchronous = OFF")       # simulation only: no need to survive a power cut here
    for name, (a, b) in SHIFTS.items():
        c.execute("INSERT INTO shift (name, start_ms, end_ms) VALUES (?, ?, ?)", (name, (T0 + a) * 1000, (T0 + b) * 1000))
    c.execute("INSERT INTO planned_stop (shift_id, start_ms, end_ms, reason) VALUES (1, ?, ?, 'break')",
              ((T0 + BREAK[0]) * 1000, (T0 + BREAK[1]) * 1000))
    for i, (no, code, qty) in enumerate([("WO-1", 101, 400), ("WO-2", 102, 5000)]):
        assert orders.handle(c, {"message_id": f"d{i}", "type": "DOWNLOAD", "order_no": no, "part_code": code,
                                 "qty": qty}, T0 * 1000)["ok"]
    assert orders.handle(c, {"message_id": "a0", "type": "ACTIVATE", "order_no": "WO-1"}, T0 * 1000)["ok"]

    clock = [0.0]
    tags = {"Hmi.nState": 6, "Hmi.nFirstOut": 0, "Hmi.nMoves": 0, "Part.nSerial": 0, "Part.nCode": 0,
            "Part.nResult": 0, "Part.rCycle": 0.0, "Part.xNew": False}

    def read(names):
        if LOST[0] <= clock[0] < LOST[1]:
            raise ConnectionError("simulated")
        return {n: tags[n] for n in names}

    def start():
        r = recorder(path, read, mono=lambda: clock[0], wall=lambda: T0 + clock[0], beat_s=30)
        r.conn.execute("PRAGMA synchronous = OFF")
        return r

    rec, i, k = start(), 0, 0
    for t in range(OFF):
        clock[0] = float(t)
        while i < len(ev) and ev[i][0] <= t:
            tags.update(ev[i][1])
            i += 1
        while k < len(parts) and parts[k]["t"] <= t:
            p = parts[k]
            tags.update({"Part.nSerial": p["n"], "Part.nCode": 0 if p["result"] == 3 else p["code"],
                         "Part.nResult": p["result"], "Part.rCycle": p["cycle"], "Part.xNew": not tags["Part.xNew"]})
            tags["Hmi.nMoves"] += 2
            k += 1
        if t == CHANGE:
            assert orders.handle(c, {"message_id": "a1", "type": "ACTIVATE", "order_no": "WO-2"},
                                 (T0 + t) * 1000)["ok"]
        rec.poll()
    rec.close()
    clock[0] = float(ON)
    rec = start()
    for t in range(ON, ON + 5):
        clock[0] = float(t)
        rec.poll()
    rec.close()

    # Test station: every fourth good part, about one in ten fails the first time
    rng, tests = random.Random(seed + 1), {}
    lost = lost_serials(parts)
    st = Station(path, report_dir or tempfile.mkdtemp(), now=lambda: (T0 + ON) * 1000)
    st.c.execute("PRAGMA synchronous = OFF")
    for p in parts:
        if p["n"] % 4 or p["result"] != 1 or p["code"] not in TYPES or p["n"] in lost:
            continue
        done = []
        while not done or (done[-1] == "FAIL" and len(done) < 2):
            bad = rng.random() < (0.1 if not done else 0.5)
            run = st.begin(f"FC-001-{p['n']:07d}", "OP-001")["run"]
            for step, value in enumerate([rng.uniform(150, 900), rng.uniform(5.1, 9) if bad else rng.uniform(0.2, 4.9),
                                          rng.uniform(4.6, 5.4)], 1):
                if st.result(run, step, value)["next"] is None:
                    break
            done.append(st.finish(run)["result"])
        tests[p["n"]] = done
    st.c.close()
    return c, {"events": ev, "parts": parts, "tests": tests}


def lost_serials(parts):
    """Made while the PLC link was down. The newest one is still in the tags when the link returns."""
    gone = [p["n"] for p in parts if LOST[0] <= p["t"] <= LOST[1]]
    return set(gone[:-1])


def show(c):
    pct = lambda x: "   n/a" if x is None else f"{100 * x:5.1f}%"
    print("shift planned unknown   run min  parts good missing  avail   perf    qual    first   OEE")
    for r in c.execute("SELECT * FROM v_shift_oee"):
        print(f"{r['name']:5} {r['planned_ms'] / 6e4:7.1f} {r['unknown_ms'] / 6e4:7.1f} {r['run_ms'] / 6e4:9.1f} "
              f"{r['total']:6} {r['good']:4} {r['missing']:7}", pct(r["availability"]), pct(r["performance"]),
              pct(r["quality"]), pct(r["first_pass_yield"]), pct(r["oee"]))
    print("\nDowntime, shift A       min   share  cumulative")
    for r in c.execute("SELECT * FROM v_pareto WHERE shift_id = 1 ORDER BY down_ms DESC, fault_id"):
        print(f"{r['name']:18} {r['down_ms'] / 6e4:8.1f} {pct(r['share'])} {pct(r['cumulative'])}")
    print("\nMean time to recover    faults    min")
    for r in c.execute("SELECT * FROM v_mttr WHERE recovered > 0 ORDER BY mttr_ms DESC"):
        print(f"{r['name']:18} {r['recovered']:9} {r['mttr_ms'] / 6e4:8.1f}")
    s = c.execute("SELECT serial FROM v_trace GROUP BY serial ORDER BY SUM(what IN ('FAULT', 'TEST_START')) DESC, serial "
                  "LIMIT 1").fetchone()[0]
    print("\nTrace of", s)
    for r in c.execute("SELECT * FROM v_trace WHERE serial = ? ORDER BY t_ms, rank", (s,)):
        print(f"  {r['t_ms']}  {r['what']:10} {r['detail']}")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        conn, _ = simulate(os.path.join(d, "mes.db"), int(sys.argv[1]) if len(sys.argv) > 1 else 1)
        show(conn)
        conn.close()
