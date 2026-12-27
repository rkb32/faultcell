"""Which alarms came next in a log, by plain counting. No model."""
import csv
import io
from collections import Counter
from datetime import datetime

TOP = 5
FEW = 10  # fewer past cases than this gets a warning


def parse(text):
    """{machine: [code, ...]} in time order. Needs a header with timestamp and alarm; serial or machine is optional."""
    rows = csv.reader(io.StringIO(text.lstrip("\ufeff").strip()))
    try:
        header = [h.strip().lower() for h in next(rows, [])]
        if "timestamp" not in header or "alarm" not in header:
            raise ValueError("the first line must name the columns timestamp and alarm (serial is optional)")
        time_at, code_at = header.index("timestamp"), header.index("alarm")
        machine_at = next((header.index(n) for n in ("serial", "machine") if n in header), None)
        events = []
        for number, row in enumerate(rows, 2):
            if not any(c.strip() for c in row):
                continue
            try:
                when = datetime.fromisoformat(row[time_at].strip())
                code = row[code_at].strip()
                machine = row[machine_at].strip() if machine_at is not None else ""
            except (ValueError, IndexError):
                raise ValueError(f"line {number} needs a time like 2027-01-31 14:05:00 and an alarm")
            if code:
                events.append((when, machine, code))
    except csv.Error as error:
        raise ValueError(f"not a CSV file: {error}")
    if not events:
        raise ValueError("no alarms in the log")
    try:
        events.sort(key=lambda e: e[0])  # stable: equal times keep their order in the file
    except TypeError:
        raise ValueError("some times have a time zone and some do not")
    logs = {}
    for _, machine, code in events:
        logs.setdefault(machine, []).append(code)
    return logs, events[-1][2]


def following(logs, current):
    """(times current was followed by another alarm, [(code, count), ...] most common first)."""
    after = Counter()
    for codes in logs.values():
        after.update(b for a, b in zip(codes, codes[1:]) if a == current)
    ranked = sorted(after.items(), key=lambda kv: (-kv[1], kv[0]))
    return sum(after.values()), ranked[:TOP]
