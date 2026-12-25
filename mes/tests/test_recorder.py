"""Recorder: locked database, crash, restart, lost PLC, clock changes, torn reads, bad data."""
import pathlib
import sqlite3
import subprocess
import sys

import pytest

import db
import recorder as rec_mod
from recorder import Recorder
from simshift import setup as new_db

CHILD = pathlib.Path(__file__).with_name("crash_child.py")
W0 = 1_000_000_000


class Rig:
    """A fake PLC with its own clock and a recorder that can be stopped and started."""
    def __init__(self, tmp, cls=Recorder, schema=db.SCHEMA, **kw):
        self.path, self.cls, self.kw = tmp / "mes.db", cls, kw
        self.c = new_db(self.path, schema)
        self.mono, self.wall_shift, self.fail, self.torn = 0.0, 0.0, False, None
        self.tags = {"Hmi.nState": 6, "Hmi.nFirstOut": 0, "Hmi.nMoves": 0, "Part.nSerial": 0, "Part.nCode": 101,
                     "Part.nResult": 1, "Part.rCycle": 12.0, "Part.xNew": False}
        self.start()

    def start(self):
        self.r = self.cls(self.path, self.read, mono=lambda: self.mono, wall=lambda: W0 + self.mono + self.wall_shift,
                          **self.kw)

    def read(self, names):
        if self.fail:
            raise ConnectionError("no link")
        v = {n: self.tags[n] for n in names}
        if self.torn:
            v.update(self.torn.pop(0))
        return v

    def step(self, seconds=1, make=0, **tags):
        self.mono += seconds
        self.tags.update({k.replace("_", "."): v for k, v in tags.items()})
        for _ in range(make):
            self.tags["Part.nSerial"] += 1
            self.tags["Part.xNew"] = not self.tags["Part.xNew"]
        self.r.poll()

    def kill(self):
        """Stop without close(): whatever was not committed is gone."""
        self.r.conn.close()

    def rows(self, sql):
        return [tuple(r) for r in self.c.execute(sql)]

    def serials(self):
        return [r[0] for r in self.rows("SELECT plc_serial FROM part ORDER BY part_id")]

    def gaps(self):
        return self.rows("SELECT first_serial, last_serial, reason FROM part_gap ORDER BY seq")

    def notes(self):
        return " | ".join(r[0] for r in self.rows("SELECT detail FROM event_log WHERE kind = 'NOTE' ORDER BY seq"))


def test_first_start_does_not_claim_older_parts(tmp_path):
    g = Rig(tmp_path)
    g.tags["Part.nSerial"] = 500
    g.step()
    g.step(make=1)
    assert g.serials() == [501] and g.gaps() == []


def test_locked_database_loses_nothing(tmp_path):
    g = Rig(tmp_path)
    g.step()
    other = sqlite3.connect(str(g.path), isolation_level=None)
    other.execute("BEGIN IMMEDIATE")
    for _ in range(5):
        g.step(make=1)
    g.step(Hmi_nState=8, Hmi_nFirstOut=2)
    assert g.serials() == [] and g.r.write_retries >= 6
    other.execute("COMMIT")
    g.step()
    assert g.serials() == [1, 2, 3, 4, 5] and g.gaps() == []
    assert g.rows("SELECT done_ms - (SELECT MIN(done_ms) FROM part) FROM part") == [(0,), (1000,), (2000,), (3000,), (4000,)]
    assert g.rows("SELECT fault_id FROM fault_event") == [(2,)]


def test_queue_full_is_reported_not_hidden(tmp_path):
    g = Rig(tmp_path, max_pending=3)
    g.step()
    other = sqlite3.connect(str(g.path), isolation_level=None)
    other.execute("BEGIN IMMEDIATE")
    for _ in range(10):
        g.step(make=1)
    other.execute("COMMIT")
    g.step()
    g.step()
    assert g.serials() == [1, 2, 3, 10] and g.gaps() == [(4, 9, "QUEUE_FULL")]
    assert "QUEUE_FULL" in g.notes() and g.rows("SELECT COUNT(*) FROM state_history WHERE state = 0 AND ended_ms > started_ms")[0][0] >= 1


def check_restart(tmp, cls=Recorder):
    g = Rig(tmp, cls)
    g.step()
    for _ in range(3):
        g.step(make=1)
    g.kill()                                    # nothing made while it was down
    g.start()
    g.step()
    assert g.serials() == [1, 2, 3] and g.gaps() == []
    g.kill()                                    # one part made while it was down: still in the tags
    g.tags.update({"Part.nSerial": 4, "Part.xNew": not g.tags["Part.xNew"]})
    g.start()
    g.step()
    assert g.serials() == [1, 2, 3, 4] and g.gaps() == []
    assert g.rows("SELECT time_exact FROM part WHERE plc_serial = 4") == [(0,)]
    g.kill()                                    # four parts made while it was down: three are gone, and we say so
    g.tags.update({"Part.nSerial": 8})
    g.start()
    g.step(5)
    g.step(make=1)
    assert g.serials() == [1, 2, 3, 4, 8, 9] and g.gaps() == [(5, 7, "RECORDER_DOWN")]
    assert g.rows("SELECT COUNT(*) FROM state_history WHERE ended_ms IS NULL") == [(1,)]


def test_restart_no_duplicate_no_hidden_loss(tmp_path):
    check_restart(tmp_path)


def test_fault_open_across_restart(tmp_path):
    g = Rig(tmp_path)
    g.step()
    g.step(Hmi_nState=8, Hmi_nFirstOut=4)
    g.kill()
    g.start()
    g.step(10, Hmi_nState=9)
    g.step(10, Hmi_nFirstOut=0, Hmi_nState=2)
    g.step(10, Hmi_nState=6)
    assert g.rows("SELECT fault_id, ended_ms - raised_ms, outcome, exact FROM fault_event") == [(4, 30000, "RECOVERED", 1)]


def check_crash(tmp, mode="normal"):
    new_db(tmp / "mes.db").close()
    p = subprocess.run([sys.executable, str(CHILD), str(tmp / "mes.db"), mode], capture_output=True, text=True, timeout=30)
    assert p.returncode == 9, p.stderr
    c = db.connect(tmp / "mes.db")
    try:
        assert c.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert c.execute("PRAGMA foreign_key_check").fetchall() == []
        # The third part was half written: neither the part nor its log line may be there
        assert [r[0] for r in c.execute("SELECT plc_serial FROM part")] == [1, 2]
        assert c.execute("SELECT COUNT(*) FROM event_log WHERE kind = 'PART'").fetchone()[0] == 2
    finally:
        c.close()


def test_killed_in_the_middle_of_a_write(tmp_path):
    check_crash(tmp_path)
    tags = {"Hmi.nState": 6, "Hmi.nFirstOut": 0, "Hmi.nMoves": 0, "Part.nSerial": 3, "Part.nCode": 101,
            "Part.nResult": 1, "Part.rCycle": 12.0, "Part.xNew": True}
    r = Recorder(tmp_path / "mes.db", lambda n: {k: tags[k] for k in n})
    r.poll()
    assert [x[0] for x in r.conn.execute("SELECT plc_serial FROM part")] == [1, 2, 3]
    assert r.conn.execute("SELECT COUNT(*) FROM part_gap").fetchone()[0] == 0
    r.close()


def test_plc_link_lost(tmp_path):
    g = Rig(tmp_path)
    g.step()
    g.step(Hmi_nState=8, Hmi_nFirstOut=3)       # fault at second 2
    g.step()                                    # last good read at second 3
    g.fail = True
    for _ in range(10):
        g.step()
    g.fail = False
    g.step(make=4, Hmi_nState=6, Hmi_nFirstOut=0)       # link back at second 14, fault already gone
    assert g.serials() == [4] and g.gaps() == [(1, 3, "PLC_LOST")]
    assert g.rows("SELECT ended_ms - started_ms FROM state_history WHERE state = 0 ORDER BY seq DESC LIMIT 1") == [(11000,)]
    assert g.rows("SELECT ended_ms - raised_ms, outcome, exact FROM fault_event") == [(1000, "RECOVERED", 0)]
    assert g.rows("SELECT recovered, not_seen, mttr_ms FROM v_mttr") == [(0, 1, None)]


def check_clock(tmp, cls=Recorder):
    g = Rig(tmp, cls)
    g.step()
    g.step(Hmi_nState=8, Hmi_nFirstOut=1)
    g.step(5)
    g.wall_shift = 3600.0                       # someone sets the PC clock one hour forward, later two hours back
    g.step(5)
    g.wall_shift = -3600.0
    g.step(5, Hmi_nFirstOut=0, Hmi_nState=6)
    assert g.rows("SELECT ended_ms - raised_ms FROM fault_event") == [(15000,)]
    assert g.notes().count("CLOCK_STEP") == 2
    g.kill()
    g.start()                                   # restart while the PC clock is behind the last record
    g.step()
    assert "CLOCK_BEHIND" in g.notes()
    t = [r[0] for r in g.rows("SELECT t_ms FROM event_log ORDER BY seq")]
    assert t == sorted(t)
    assert g.rows("SELECT COUNT(*) FROM rejected_event") == [(0,)]


def test_clock_changes(tmp_path):
    check_clock(tmp_path)


def check_torn_read(tmp, cls=Recorder):
    """The serial is already new while code and result still belong to the part before."""
    g = Rig(tmp, cls)
    g.step()
    g.torn = [{"Part.nCode": 102, "Part.nResult": 2}, {"Part.nCode": 101, "Part.nResult": 2}]
    g.step(make=1)
    g.torn = None
    assert g.rows("SELECT code_read, result FROM part") == [(101, 1)]


def test_torn_read(tmp_path):
    check_torn_read(tmp_path)


def test_counter_reset_opens_a_new_epoch(tmp_path):
    g = Rig(tmp_path)
    g.step()
    g.step(make=1), g.step(make=1)
    g.step(Part_nSerial=1, Part_xNew=True)
    assert g.rows("SELECT serial FROM part ORDER BY part_id") == [("FC-001-0000001",), ("FC-001-0000002",), ("FC-002-0000001",)]
    assert g.rows("SELECT reason FROM serial_epoch") == [("FIRST_START",), ("COUNTER_RESET",)]


@pytest.mark.parametrize("tags,note", [({"Part_nResult": 0}, "BAD_PART_DATA"), ({"Part_rCycle": -1.0}, "BAD_CYCLE")])
def test_bad_values_leave_a_note(tmp_path, tags, note):
    g = Rig(tmp_path)
    g.step()
    g.step(make=1, **tags)
    assert note in g.notes()
    assert len(g.serials()) + len(g.gaps()) == 1        # either a part or a reported gap, never nothing


def test_nan_cycle_and_unknown_state(tmp_path):
    g = Rig(tmp_path)
    g.step()
    g.step(make=1, Part_rCycle=float("nan"))
    g.step(Hmi_nState=77)
    assert g.rows("SELECT cycle_ms FROM part") == [(None,)] and "BAD_STATE 77" in g.notes()
    assert g.rows("SELECT state FROM state_history WHERE ended_ms IS NULL") == [(0,)]


def test_two_parts_between_polls_and_toggle_check(tmp_path):
    g = Rig(tmp_path)
    g.step()
    g.step(make=2)
    assert g.serials() == [2] and g.gaps() == [(1, 1, "BETWEEN_POLLS")] and "TOGGLE" not in g.notes()
    g.step(Part_nSerial=3)                      # serial moved but the toggle bit did not
    assert "TOGGLE_MISMATCH" in g.notes()


def test_recovery_steps_belong_to_the_open_fault(tmp_path):
    g = Rig(tmp_path)
    g.step()
    with pytest.raises(ValueError):
        rec_mod.record_step(g.c, "CLOSE_GATE", 0)
    g.step(Hmi_nState=8, Hmi_nFirstOut=2)
    at = int((W0 + g.mono) * 1000)
    assert rec_mod.record_step(g.c, "CLOSE_GATE", at, 1) == 1
    assert rec_mod.record_step(g.c, "PRESS_RELAY_RESET", at + 10, 1) == 2
    with pytest.raises(sqlite3.IntegrityError):
        rec_mod.record_step(g.c, "NOT_AN_ACTION", at + 20)
    with pytest.raises(sqlite3.IntegrityError, match="outside its fault"):
        rec_mod.record_step(g.c, "CLOSE_GATE", at - 5000)
