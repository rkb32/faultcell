"""Paper check of written recovery steps: flags risky step ORDER. No simulation, no machine.

It only reads the list. It cannot prove that the machine restarts, that the steps fix the cause, or that a
list without findings is safe.

Usage: python web/paper_check.py FILE   (alarms.json format, or CSV with columns alarm,step or alarm,steps)
Exit code 1 if anything is flagged or not recognised.
"""
import csv
import io
import json
import re
import sys
from pathlib import Path

RULES = {
    "REACH_NO_LOCK": "Hands go into the machine while no personal lock is applied",
    "LOCK_LEFT_ON": "A personal lock is applied and not removed before closing or restarting",
    "NO_AREA_CHECK": "Safety reset or motion after someone went in, without checking the area is clear",
    "GATE_LEFT_OPEN": "Safety reset or motion while the opened guard was not closed",
    "CLEAR_BEFORE_CAUSE": "The alarm is cleared before the cause is removed",
    "MOTION_BEFORE_RESET": "A motion command comes before the safety reset or the guard closing that follows it",
}

# Step codes used in alarms.json
CODES = {
    "CHECK_AREA_CLEAR": "area", "OPEN_GATE": "open", "CLOSE_GATE": "close", "LOCK_GATE": "lock",
    "UNLOCK_GATE": "unlock", "PRESS_RELAY_RESET": "safety_reset", "HMI_CLEAR": "clear", "HMI_HOME": "motion",
    "HMI_ROBOT_HOME": "motion", "HMI_START": "motion", "JOG_OFF_LIMIT": "jog", "HMI_ROBOT_RESET": "other",
    "HMI_RESET": "other", "REMOVE_JAM": "reach", "REPAIR_HOME_SWITCH": "reach", "CLEAR_ROBOT_COLLISION": "reach",
    "FREE_ROBOT": "reach", "REPAIR_HOME_SIGNAL": "reach", "REMOVE_DROPPED_PART": "reach",
    "CLEAN_CAMERA_LENS": "reach", "RELEASE_ESTOP": "fix", "RESET_BREAKER": "fix", "REPAIR_DRIVE": "fix",
    "RESTART_CAMERA": "fix", "CHECK_MOTOR": "other", "CHECK_RELAY": "other", "CHECK_ROBOT_POSITION": "other",
}
# Free text, first match wins
WORDS = [
    ("unlock", r"\bunlock|(remove|take)\b.*\b(padlock|lock)\b|remove (lockout|tagout)"),
    # an action: a verb that puts a lock on, or a step (or "and ..." part) that starts with lock / tag out
    ("lock", r"\b(apply|attach|hang|put|fit|place|add|install)\b.*\b(padlock|lock(out)?|loto|tag(out)?)\b"
             r"|(^|\b(and|then) )(\w+ )?(lock ?out|loto|tag ?out|padlock|lock)\b|\block (it |them )?out\b"),
    ("area", r"(check|make sure|confirm|verify).*(nobody|no one|area|everyone|clear of people)|area (is )?clear"),
    ("safety_reset", r"(safety|relay|guard) ?(relay )?reset|reset (the )?(safety|relay)"),
    ("clear", r"(clear|reset|ack\w*|acknowledge) (the )?(alarm|fault|error)|press clear|^ack"),
    ("reach", r"\b(remove|clear|pull|free|unjam|take out|clean|replace|repair|adjust|tighten)\b.*\b(jam|part|product|"
              r"box|debris|blockage|obstruction|sensor|switch|lens|gripper|belt|chain|collision)|reach in|unjam"),
    ("open", r"\bopen\b.*\b(gate|guard|door|cover)"),
    ("close", r"\bclose\b.*\b(gate|guard|door|cover)"),
    ("jog", r"\bjog\b|\binch\b"),
    ("motion", r"\b(home|start|restart|resume|cycle start|run)\b"),
    ("fix", r"\b(release|reset|switch|restart|replace|repair)\b.*\b(e ?stop|breaker|camera|drive|fuse|power)"),
]
# A negated step, or a look at a lock, does not do the thing it names
NEGATION = r"\b(not|never|don t|without|no need)\b"
INSPECTION = r"^(check|inspect|verify|test|examine|look|confirm|make sure|ensure|see)\b|\b(check|test|inspection)$"


def classify(step):
    """(kind, recognised). 'area', 'lock', ... ; unknown steps are reported, never silently passed."""
    code = step.strip().upper()
    if code in CODES:
        return CODES[code], True
    text = " ".join(re.sub(r"[^a-z0-9]+", " ", step.lower()).split())
    if re.search(NEGATION, text):
        return "other", False
    for kind, pattern in WORDS:
        if kind in ("lock", "unlock") and re.search(INSPECTION, text):
            continue
        if re.search(pattern, text):
            return kind, True
    return "other", False


def check_steps(steps):
    """Findings for one alarm's steps: dicts with rule, step number (from 1), step, fix."""
    kinds = [classify(s)[0] for s in steps]
    found = []

    def flag(rule, i, fix):
        if not any(f["rule"] == rule for f in found):  # one finding per rule, at the first place
            found.append({"rule": rule, "number": i + 1, "step": steps[i], "fix": fix})

    locked = opened = entered = False
    for i, kind in enumerate(kinds):
        name = steps[i]
        if kind == "open":
            opened = entered = True
        elif kind == "close":
            opened = False
            if locked:
                flag("LOCK_LEFT_ON", i, f"Remove the personal lock before '{name}'")
        elif kind == "lock":
            locked = True
        elif kind == "unlock":
            locked = False
        elif kind == "area":
            entered = False
        elif kind == "reach":
            entered = True
            if not locked:
                flag("REACH_NO_LOCK", i, f"Open the guard and apply a personal lock before '{name}', remove it after")
        elif kind in ("safety_reset", "motion", "jog"):
            if entered:
                flag("NO_AREA_CHECK", i, f"Check that nobody is inside, just before '{name}'")
            if opened:
                flag("GATE_LEFT_OPEN", i, f"Close the guard before '{name}'")
            if locked:
                flag("LOCK_LEFT_ON", i, f"Remove the personal lock before '{name}'")
        if kind in ("motion", "jog") and any(k in ("safety_reset", "close") for k in kinds[i + 1:]):
            flag("MOTION_BEFORE_RESET", i, f"Move '{name}' after the guard is closed and the safety reset is done")
        if kind == "clear":
            later = [steps[j] for j in range(i + 1, len(kinds)) if kinds[j] in ("fix", "reach")]
            if later:
                flag("CLEAR_BEFORE_CAUSE", i, f"Move '{name}' after '{later[-1]}'")
    if locked:
        flag("LOCK_LEFT_ON", len(steps) - 1, "Add a step to remove the personal lock")
    return found


def parse(text):
    """alarms.json format or CSV -> {alarm: {"name": str, "steps": [str]}}. Raises ValueError with a plain reason."""
    text = text.lstrip("\ufeff").strip()
    if not text:
        raise ValueError("the list is empty")
    if text.startswith("{"):
        try:
            data = json.loads(text)
        except (json.JSONDecodeError, RecursionError) as error:
            raise ValueError(f"not valid JSON: {error}") from None
        alarms = {}
        for key, item in data.items():
            steps = item.get("steps") if isinstance(item, dict) else None
            if not isinstance(steps, list) or not steps or not all(isinstance(s, str) and s.strip() for s in steps):
                raise ValueError(f"alarm {key!r} needs a non-empty list of text 'steps'")
            alarms[key] = {"name": str(item.get("name", "")), "steps": steps}
        if not alarms:
            raise ValueError("no alarms in the file")
        return alarms
    try:
        rows = list(csv.DictReader(io.StringIO(text), skipinitialspace=True))
    except csv.Error as error:
        raise ValueError(f"not readable CSV: {error}") from None
    head = {str(h).strip().lower(): h for h in (rows[0] if rows else {}) if h is not None}
    key = next((head[h] for h in ("alarm", "id", "name") if h in head), None)
    column = next((head[h] for h in ("steps", "step") if h in head), None)
    if not key or not column:
        raise ValueError("CSV needs a header with alarm (or id, name) and step (or steps), plus at least one row")
    alarms = {}
    for line, row in enumerate(rows, 2):
        if None in row:
            raise ValueError(f"CSV line {line}: too many columns (put quotes around text with commas)")
        alarm, value = (row[key] or "").strip(), (row[column] or "").strip()
        if not alarm or not value:
            raise ValueError(f"CSV line {line}: alarm and step must both be filled in")
        entry = alarms.setdefault(alarm, {"name": (row.get(head.get("name")) or "").strip(), "steps": []})
        # "steps" holds a whole list in one cell; "step" is one step per row, in order
        parts = re.split(r"[;|>]", value) if column.strip().lower() == "steps" else [value]
        entry["steps"] += [p.strip() for p in parts if p.strip()]
    return alarms


def check(alarms):
    return [{"alarm": key, "name": item["name"], "findings": check_steps(item["steps"]),
             "unknown": [s for s in item["steps"] if not classify(s)[1]]} for key, item in alarms.items()]


def main():
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    try:
        results = check(parse(Path(sys.argv[1]).read_text(encoding="utf-8-sig")))
    except (OSError, ValueError) as error:
        print(f"Cannot check: {error}")
        return 2
    for r in results:
        print(f"{r['alarm']} {r['name']}: {'' if r['findings'] or r['unknown'] else 'no rule triggered'}")
        for f in r["findings"]:
            print(f"  step {f['number']} {f['step']}: {RULES[f['rule']]}. Fix: {f['fix']}")
        for step in r["unknown"]:
            print(f"  NOT CHECKED, step not recognised: {step}")
    print("Order check only. It cannot prove the machine restarts or that a list is safe.")
    return 1 if any(r["findings"] or r["unknown"] for r in results) else 0


if __name__ == "__main__":
    sys.exit(main())
