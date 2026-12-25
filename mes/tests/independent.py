"""Second calculation of every report number, from the simulator's own list of what happened.

It never opens the database. It walks the day second by second and counts, instead of cutting intervals like the SQL does.
"""
from collections import Counter, defaultdict

from simshift import BREAK, CHANGE, LOST, OFF, SHIFTS, TYPES, lost_serials

STOP = set(range(*BREAK))


def recompute(truth):
    changes = defaultdict(list)
    for t, ch in truth["events"]:
        changes[t].append(ch)
    state, down, faults = [], [], []
    cur = latched = open_fault = 0
    for t in range(86400):
        for ch in changes[t]:
            cur, new = ch.get("Hmi.nState", cur), ch.get("Hmi.nFirstOut", latched)
            if new and new != latched:
                if open_fault:
                    faults[-1][2:] = [t, "SUPERSEDED"]
                faults.append([new, t, None, None])
                open_fault = new
            latched = new
            if cur == 6 and not latched and open_fault:
                faults[-1][2:] = [t, "RECOVERED"]
                open_fault = 0
        state.append(cur)
        down.append(open_fault)
    known = [t < OFF - 1 and not LOST[0] - 1 <= t < LOST[1] for t in range(86400)]

    # Parts as the recorder could see them
    lost, seen, good_wo1, order = lost_serials(truth["parts"]), {}, 0, 101
    for p in truth["parts"]:
        if p["n"] in lost:
            continue
        t = LOST[1] if LOST[0] <= p["t"] <= LOST[1] else p["t"]
        order = 102 if t >= CHANGE else order
        ideal = TYPES[p["code"]] if p["result"] != 3 and p["code"] in TYPES else TYPES.get(order, 10000)
        if order == 101 and p["result"] == 1 and p["code"] == 101:
            good_wo1 += 1
            order = None if good_wo1 == 400 else order
        verdict = truth["tests"].get(p["n"], ["PASS"])
        seen[p["n"]] = dict(p, t=t, ideal=ideal, good=p["result"] == 1 and verdict[-1] == "PASS",
                            first=p["result"] == 1 and verdict[0] == "PASS")

    out = {"faults": faults, "parts": seen, "shift": {}, "pareto": {}}
    for name, (a, b) in SHIFTS.items():
        secs = [t for t in range(a, b) if t not in STOP]
        mine = [p for p in seen.values() if a <= p["t"] < b]
        unknown = sum(not known[t] for t in secs)
        run = sum(known[t] and state[t] == 6 for t in secs)
        rec, n, good = len(secs) - unknown, len(mine), sum(p["good"] for p in mine)
        ideal = sum(p["ideal"] for p in mine) / 1000
        r = {"planned_ms": len(secs) * 1000, "unknown_ms": unknown * 1000, "run_ms": run * 1000, "total": n, "good": good,
             "first_good": sum(p["first"] for p in mine), "missing": len(lost) if a <= LOST[1] < b else 0,
             "availability": run / rec if rec else None, "performance": ideal / run if run else None,
             "quality": good / n if n else None}
        r["first_pass_yield"] = r["first_good"] / n if n else None
        r["oee"] = None if not rec else 0.0 if not n else r["availability"] * r["performance"] * r["quality"]
        out["shift"][name] = r
        c = Counter(down[t] for t in secs if down[t])
        out["pareto"][name] = {f: (s * 1000, sum(1 for x in faults if x[0] == f and a <= x[1] < b)) for f, s in c.items()}
    out["hours"] = Counter((t // 3600, down[t]) for t in range(86400) if down[t])
    out["mttr"] = defaultdict(list)
    for f, a, b, how in faults:
        if how == "RECOVERED":
            out["mttr"][f].append((b - a) * 1000)
    return out
