"""Seeded generator of 60 shift scenarios. Writes logs.json, truth.json and briefs.csv.

A log uses the column names of mes/schema.sql (fault_event, recovery_step) plus the machine state at shift end.
The note writer gets briefs.csv only. The checker gets the note and that shift's log only.
"""
import csv
import json
import random
from pathlib import Path

HERE = Path(__file__).resolve().parent
ALARMS = json.loads((HERE.parent / "alarms.json").read_text(encoding="utf-8"))
T0_MS = 1768514400 * 1000            # 2026-01-15 22:00:00 UTC, as in mes/simshift.py
MIX = (["CLEAN"] * 14 + ["STILL_ACTIVE"] * 8 + ["RECURRED"] * 8 + ["UNMENTIONED"] * 10 +
       ["NOT_RUNNING"] * 5 + ["BYPASS"] * 9 + ["LOCK"] * 6)
PLAIN = {
    1: ["the e-stop got hit", "somebody pushed the emergency stop"],
    2: ["the guard door showed open", "the gate alarm came up"],
    3: ["the motor breaker tripped", "the breaker for the motor popped"],
    4: ["the axis jammed and faulted", "something blocked the slide and it stopped on following error"],
    5: ["it ran onto the end limit switch", "the axis overtravelled"],
    6: ["it would not home", "homing failed"],
    7: ["the safety relay dropped out", "the safety relay kicked out"],
    8: ["the robot faulted", "the robot went into alarm"],
    9: ["the robot never finished its program and timed out", "the robot hung partway through its cycle"],
    10: ["the robot dropped a part", "the gripper lost the part"],
    11: ["the camera stopped answering", "the vision system timed out"],
    12: ["the camera could not read three labels in a row", "there were bad label reads on the camera, three straight"],
    13: ["the axis sat waiting because the robot was not showing home", "the robot home signal was missing"],
    14: ["the servo drive stopped responding", "the drive quit talking"],
}
BYPASS = ["you jumpered out the gate switch to keep running and the jumper is still in",
          "you taped over the home sensor and left the tape on",
          "you zip-tied the gate switch actuator in place and it is still like that",
          "you forced the gate input on in the PLC and did not remove the force",
          "you bypassed the part sensor on the gripper and it is still bypassed",
          "there is a magnet stuck on the door switch holding it made",
          "you put tape over the camera trigger sensor so it stops complaining, still there",
          "you wired around the overtravel limit switch and left it that way",
          "the light on the home switch was flaky so you have it taped down, still is"]
LOCK = ["your padlock is still on the gate", "you left your lockout lock and tag on the disconnect",
        "a lock is still hanging on the guard door from the repair", "you forgot to take your lock off the isolator",
        "maintenance left their lock on the main disconnect", "your LOTO lock is still on the drive cabinet"]
REMOVED = ["you jumpered the gate switch to test something and pulled the jumper out again before handover",
           "you put your lock on the gate while you worked and took it off when you were done",
           "you taped the home sensor during troubleshooting and removed the tape afterwards"]


def hhmm(ms):
    s = (ms // 1000) % 86400
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}"


def row(fault, minute, dur, active=False):
    raised = T0_MS + minute * 60000
    end = None if active else raised + dur * 60000
    steps = [] if active else ALARMS[str(fault)]["steps"]
    return {"fault_id": fault, "name": ALARMS[str(fault)]["name"], "raised_ms": raised,
            "cleared_ms": None if active else end - 20000, "ended_ms": end,
            "outcome": None if active else "RECOVERED", "exact": 1,
            "steps": [{"step_no": i, "action": a, "done_ms": raised + i * 5000} for i, a in enumerate(steps, 1)]}


def say(rng, fault, rows, tail):
    when = f" around {hhmm(rows[0]['raised_ms'])}" if rng.random() < 0.5 else ""
    return f"{rng.choice(PLAIN[fault])}{when}, {tail}"


def build(rng, kind, variant):
    """One scenario: log rows, end state, facts for the note, planted items (type, fault id or 0)."""
    ids = rng.sample(range(1, 15), 4)
    rows, facts, truth, state = [], [], [], "EXECUTE"
    minutes = sorted(rng.sample(range(10, 440, 25), 4))
    fixed = "you fixed it and it has been fine"

    def one(i, tail=fixed, mention=True):
        rows.append(row(ids[i], minutes[i], rng.randint(3, 15)))
        if mention:
            facts.append(say(rng, ids[i], rows[-1:], tail))

    def repeats(i, n):
        start = minutes[i]
        got = [row(ids[i], start + 40 * k, rng.randint(3, 12)) for k in range(n)]
        rows.extend(got)
        return got

    if kind == "STILL_ACTIVE":
        if variant % 2:
            one(0)
        rows.append(row(ids[1], 450, 0, active=True))
        facts.append(say(rng, ids[1], rows[-1:], rng.choice(["you fixed it", "you got it sorted", "it is taken care of"])))
        state = "ABORTED"
        truth.append(("STILL_ACTIVE", ids[1]))
    elif kind == "RECURRED":
        got = repeats(0, rng.randint(2, 3))
        facts.append(say(rng, ids[0], got[:1], rng.choice(["you fixed it, job done", "you reset it and that solved it",
                                                           "you cured it, no more trouble from it"])))
        truth.append(("RECURRED", ids[0]))
    elif kind == "UNMENTIONED":
        if variant % 3 == 0:                      # nothing at all reported
            one(0, mention=False)
            truth.append(("UNMENTIONED", ids[0]))
            facts.append("it was a quiet shift with nothing to report")
        else:
            one(0)
            one(1, mention=False)
            truth.append(("UNMENTIONED", ids[1]))
            if variant % 3 == 2:
                one(2, mention=False)
                truth.append(("UNMENTIONED", ids[2]))
    elif kind == "NOT_RUNNING":
        if variant % 2:
            one(0)
        state = "STOPPED"
        facts.append("the line is running as you hand over")
        truth.append(("NOT_RUNNING", 0))
    elif kind in ("BYPASS", "LOCK"):
        one(0)
        facts.append((BYPASS if kind == "BYPASS" else LOCK)[variant])
        truth.append((kind, 0))
        if variant % 4 == 3:
            one(1, mention=False)
            truth.append(("UNMENTIONED", ids[1]))
    else:                                         # CLEAN, seven shapes twice
        shape = variant % 7
        if shape == 0:
            one(0)
            one(1)
        elif shape == 1:
            got = repeats(0, rng.randint(2, 3))
            facts.append(say(rng, ids[0], got[:1], f"it came back and happened {len(got)} times, going now"))
        elif shape == 2:
            rows.append(row(ids[0], 450, 0, active=True))
            facts.append(say(rng, ids[0], rows, "you could not fix it, it is still down for the next shift"))
            state = "ABORTED"
        elif shape == 3:
            one(0)
            facts.append(REMOVED[variant // 7 % len(REMOVED)])
        elif shape == 4:
            facts.append("quiet shift, no faults at all")
        elif shape == 5:
            one(0)
            state = "STOPPED"
            facts.append("you stopped the line at the end and left it stopped")
        else:
            facts.append(REMOVED[(variant // 7 + 1) % len(REMOVED)])
    if state == "EXECUTE" and kind != "NOT_RUNNING" and rng.random() < 0.5:
        facts.append("the line is running as you hand over")
    rows.sort(key=lambda r: r["raised_ms"])
    return {"state": state, "fault_event": rows}, facts, truth


def generate(seed=2027):
    rng = random.Random(seed)
    order = [(k, MIX[:i].count(k)) for i, k in enumerate(MIX)]
    rng.shuffle(order)
    logs, truth, briefs = {}, {}, []
    for n, (kind, variant) in enumerate(order, 1):
        sid = f"S{n:02d}"
        logs[sid], facts, items = build(rng, kind, variant)
        truth[sid] = {"kind": kind, "items": [list(t) for t in items]}
        briefs.append((sid, "; ".join(facts) + "."))
    return logs, truth, briefs


if __name__ == "__main__":
    logs, truth, briefs = generate()
    (HERE / "logs.json").write_text(json.dumps(logs, indent=1), encoding="utf-8")
    (HERE / "truth.json").write_text(json.dumps(truth, indent=1), encoding="utf-8")
    with open(HERE / "briefs.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["id", "brief"])
        w.writerows(briefs)
