"""Database connection, creation and transactions."""
import contextlib
import json
import pathlib
import sqlite3
import time

HERE = pathlib.Path(__file__).parent
SCHEMA = (HERE / "schema.sql").read_text(encoding="utf-8")
REPORTS = (HERE / "reports.sql").read_text(encoding="utf-8")


def connect(path, busy_s=0.05):
    """Short lock wait by default: the recorder must keep polling while another program writes."""
    c = sqlite3.connect(str(path), timeout=busy_s, isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys = ON")
    c.execute("PRAGMA journal_mode = WAL")
    c.execute("PRAGMA synchronous = FULL")      # a commit is on the disk before we go on
    return c


def create(path, schema=SCHEMA, reports=REPORTS):
    c = connect(path)
    c.executescript("BEGIN;" + schema + reports + "COMMIT;")
    alarms = HERE.parent / "alarms.json"
    if alarms.exists():
        names = {s if isinstance(s, str) else s.get("action", str(s)) for s in _steps(json.loads(alarms.read_text()))}
        c.executemany("INSERT OR IGNORE INTO action_def VALUES (?)", [(n,) for n in sorted(names)])
    return c


def _steps(node):
    """All recovery actions in alarms.json, whatever the nesting."""
    if isinstance(node, list):
        for x in node:
            yield from _steps(x) if isinstance(x, (list, dict)) else [x]
    elif isinstance(node, dict):
        for x in node.values():
            if isinstance(x, (list, dict)):
                yield from _steps(x)


@contextlib.contextmanager
def tx(c, wait_s=0.0):
    """All or nothing. Waits up to wait_s for the write lock, then raises OperationalError."""
    end = time.monotonic() + wait_s
    while True:
        try:
            c.execute("BEGIN IMMEDIATE")
            break
        except sqlite3.OperationalError:
            if time.monotonic() >= end:
                raise
            time.sleep(0.02)
    try:
        yield c
        c.execute("COMMIT")
    except BaseException:
        if c.in_transaction:
            c.execute("ROLLBACK")
        raise


def now_ms():
    return int(time.time() * 1000)
