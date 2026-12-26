"""Recorder: polls PLC tags through read(names) -> dict and writes what changed.

Rules
- What we did not see is written as UNKNOWN time or a serial gap, never guessed.
- Times come from a monotonic clock set once from the PC clock, so a clock change cannot bend a duration.
- Detection works in memory and writes go through a queue, so a locked database delays rows but loses none.
"""
import math
import sqlite3
import time
from collections import deque

import db

TAGS = ["Hmi.nState", "Hmi.nFirstOut", "Hmi.nMoves",
        "Part.nSerial", "Part.nCode", "Part.nResult", "Part.rCycle", "Part.xNew"]
PART_TAGS = TAGS[3:]
UNKNOWN, EXECUTE = 0, 6
STATES = {1, 2, 4, 6, 7, 8, 9, 15}
FAULTS = set(range(1, 15))
CLOCK_STEP_MS = 2000


class Recorder:
    def __init__(self, path, read, mono=time.monotonic, wall=time.time, beat_s=1.0, max_pending=20000):
        self.read, self.mono, self.wall = read, mono, wall
        self.beat_ms, self.max_pending = int(beat_s * 1000), max_pending
        self.conn = db.connect(path)
        # a database made before these alarms existed has no definition for them
        self.conn.execute("INSERT OR IGNORE INTO fault_def VALUES (13,'ROBOT_NOT_AT_HOME'),(14,'DRIVE_FAULT')")
        self.pending = deque()
        self.write_retries = 0
        self.bit = self.moves = None        # not known until the first good read
        self.connected = False
        self.gap_reason = "RECORDER_DOWN"
        self.bad_state_noted = False
        self._start()

    # ----- clock -----
    def _wall_ms(self):
        return int(round(self.wall() * 1000))

    def _now(self):
        return self.t0 + int(round((self.mono() - self.m0) * 1000))

    # ----- start: continue exactly where the database stops -----
    def _start(self):
        wall = self._wall_ms()
        self.m0 = self.mono()
        c = self.conn
        with db.tx(c, wait_s=30):
            last = c.execute("SELECT MAX(last_poll_ms) FROM recorder_run").fetchone()[0]
            self.t0 = start = wall if last is None else max(wall, last)
            self.offset = wall - start
            self.run_id = c.execute("INSERT INTO recorder_run (started_ms, last_poll_ms) VALUES (?, ?)",
                                    (start, start)).lastrowid
            if last is not None and wall < last:
                self._write(("note", start, wall, start, f"CLOCK_BEHIND {last - wall} ms"))
            row = c.execute("SELECT state, started_ms FROM state_history WHERE ended_ms IS NULL").fetchone()
            if row is None or row["state"] != UNKNOWN:
                self.last_good = start if last is None else last
                self._write(("state", start, wall, self.last_good, UNKNOWN))
            else:
                self.last_good = row["started_ms"]
            self.state = UNKNOWN
            self._load(c)
        self.last_beat = start

    def _load(self, c):
        ep = c.execute("SELECT epoch, baseline FROM serial_epoch ORDER BY epoch DESC LIMIT 1").fetchone()
        self.serial = None
        if ep:
            made = c.execute("SELECT MAX(plc_serial) FROM part WHERE epoch = ?", (ep["epoch"],)).fetchone()[0]
            gone = c.execute("SELECT MAX(last_serial) FROM part_gap WHERE epoch = ?", (ep["epoch"],)).fetchone()[0]
            self.serial = max(ep["baseline"], made or 0, gone or 0)
        f = c.execute("SELECT fault_id, cleared_ms FROM fault_event WHERE ended_ms IS NULL").fetchone()
        self.open_fault = f["fault_id"] if f else 0
        self.latched = f["fault_id"] if f and f["cleared_ms"] is None else 0

    # ----- one poll -----
    def poll(self):
        t, wall = self._now(), self._wall_ms()
        if len(self.pending) >= self.max_pending:
            self._lose(t, wall, "QUEUE_FULL", "database not writable")
            return self._flush(t) and False
        try:
            v = self.read(TAGS)
            v = {k: _clean(v[k]) for k in TAGS}
            part = None
            if self.serial is not None and v["Part.nSerial"] != self.serial:
                part = self._stable(v)
        except Exception as e:      # whatever went wrong, we do not know what the machine did
            self._lose(t, wall, "PLC_LOST", repr(e)[:200])
            self._flush(t)
            return False
        self._clock(t, wall)
        self._faults(v, t, wall)
        self._parts(v, part, t, wall)
        self._states(v, t, wall)
        self.connected, self.last_good, self.gap_reason = True, t, "BETWEEN_POLLS"
        self._flush(t)
        return True

    def run(self, stop, period_s=0.1):
        while not stop.is_set():
            self.poll()
            stop.wait(period_s)
        self.close()

    def close(self):
        ok = self._flush(self._now(), force=True)
        self.conn.close()
        return ok

    def _add(self, *event):
        self.pending.append(event)

    def _lose(self, t, wall, reason, text):
        if self.state != UNKNOWN or self.connected:
            self._add("note", t, wall, t, f"{reason} {text}")
        if self.state != UNKNOWN:
            self._add("state", t, wall, self.last_good, UNKNOWN)
        self.state, self.connected = UNKNOWN, False
        self.gap_reason = reason

    def _stable(self, v):
        """The tags are not read in one PLC cycle. Accept a part only after two equal reads in a row."""
        a = {k: v[k] for k in PART_TAGS}
        for _ in range(5):
            b = self.read(PART_TAGS)
            b = {k: _clean(b[k]) for k in PART_TAGS}
            if a == b:
                return a
            a = b
        return None

    def _clock(self, t, wall):
        offset = wall - t
        if abs(offset - self.offset) > CLOCK_STEP_MS:
            self._add("note", t, wall, t, f"CLOCK_STEP {offset - self.offset} ms")
            self.offset = offset

    def _faults(self, v, t, wall):
        f = v["Hmi.nFirstOut"]
        if f != 0 and f not in FAULTS:
            f = 99
        end, exact = (t, 1) if self.connected else (self.last_good, 0)
        if f != self.latched:
            if f:
                if self.open_fault:
                    self._add("fault_end", t, wall, end, "SUPERSEDED", exact)
                self._add("fault", t, wall, t, f, exact)
                self.open_fault = f
            elif self.open_fault:
                self._add("fault_clear", t, wall, end)
            self.latched = f
        if f == 0 and self.open_fault and v["Hmi.nState"] == EXECUTE:
            self._add("fault_end", t, wall, end, "RECOVERED", exact)
            self.open_fault = 0

    def _parts(self, v, part, t, wall):
        s, bit = v["Part.nSerial"], bool(v["Part.xNew"])
        if self.serial is None:             # parts made before the first start are not ours
            self.serial, self.bit = max(0, s), bit
            self._add("epoch", t, wall, t, self.serial, "FIRST_START")
            return
        if s == self.serial:
            if self.connected and self.bit is not None and bit != self.bit:
                self._add("note", t, wall, t, f"TOGGLE_WITHOUT_SERIAL {s}")
            self.bit = bit
            return
        if part is None:                    # values still moving: the next poll tries again
            return
        s, bit, check = max(0, part["Part.nSerial"]), bool(part["Part.xNew"]), self.connected
        if s < self.serial:                 # counter restarted, for example after a program download
            self._add("epoch", t, wall, t, 0, "COUNTER_RESET")
            self.serial, check = 0, False
        n = s - self.serial
        if n > 1:
            self._add("gap", t, wall, t, self.serial + 1, s - 1, self.gap_reason)
        if check and n and self.bit is not None and (bit != self.bit) != (n % 2 == 1):
            self._add("note", t, wall, t, f"TOGGLE_MISMATCH at {s}")
        if n:
            code, result = part["Part.nCode"], part["Part.nResult"]
            if result in (1, 2, 3):
                self._add("part", t, wall, t, s, None if result == 3 else code, result, part["Part.rCycle"],
                          int(self.connected))
            else:
                self._add("note", t, wall, t, f"BAD_PART_DATA serial {s} result {result}")
                self._add("gap", t, wall, t, s, s, "BAD_DATA")
        self.serial, self.bit = s, bit

    def _states(self, v, t, wall):
        st, moves = v["Hmi.nState"], v["Hmi.nMoves"]
        if st not in STATES:
            if not self.bad_state_noted:
                self._add("note", t, wall, t, f"BAD_STATE {st}")
            self.bad_state_noted, st = True, UNKNOWN
        else:
            self.bad_state_noted = False
        if self.connected and self.moves is not None and moves != self.moves and EXECUTE not in (self.state, st):
            self._add("note", t, wall, t, "MISSED_RUN moves counted without EXECUTE seen")
        self.moves = moves
        if st != self.state:
            self._add("state", t, wall, t, st)
            self.state = st

    # ----- writing -----
    def _flush(self, t, force=False):
        if not self.pending and not force and t - self.last_beat < self.beat_ms:
            return True
        c = self.conn
        try:
            with db.tx(c):
                self._write_all(c)
                c.execute("UPDATE recorder_run SET last_poll_ms = MAX(last_poll_ms, ?) WHERE run_id = ?",
                          (t, self.run_id))
        except sqlite3.OperationalError:    # locked or disk full: keep the queue, try at the next poll
            self.write_retries += 1
            return False
        self.pending.clear()
        self.last_beat = t
        return True

    def _write_all(self, c):
        for event in self.pending:
            c.execute("SAVEPOINT one")
            try:
                self._write(event)
            except sqlite3.IntegrityError as e:
                c.execute("ROLLBACK TO one")
                c.execute("INSERT INTO rejected_event (t_ms, event, error) VALUES (?, ?, ?)",
                          (event[1], repr(event), str(e)))
            c.execute("RELEASE one")

    def _log(self, t, wall, kind, detail):
        return self.conn.execute("INSERT INTO event_log (run_id, t_ms, wall_ms, kind, detail) VALUES (?, ?, ?, ?, ?)",
                                 (self.run_id, t, wall, kind, detail)).lastrowid

    def _write(self, event):
        kind, t, wall, at, *a = event
        getattr(self, "_w_" + kind)(self.conn, t, wall, at, *a)

    def _w_note(self, c, t, wall, at, text):
        self._log(t, wall, "NOTE", text)

    def _w_state(self, c, t, wall, at, state):
        seq = self._log(t, wall, "STATE", str(state))
        c.execute("UPDATE state_history SET ended_ms = ? WHERE cell_id = 1 AND ended_ms IS NULL", (at,))
        c.execute("INSERT INTO state_history VALUES (?, 1, ?, ?, NULL)", (seq, state, at))

    def _w_fault(self, c, t, wall, at, fault, exact):
        seq = self._log(t, wall, "FAULT", str(fault))
        c.execute("INSERT INTO fault_event VALUES (?, 1, ?, ?, NULL, NULL, NULL, ?)", (seq, fault, at, exact))

    def _w_fault_clear(self, c, t, wall, at):
        self._log(t, wall, "FAULT_CLEAR", "")
        c.execute("UPDATE fault_event SET cleared_ms = ? WHERE cell_id = 1 AND ended_ms IS NULL", (at,))

    def _w_fault_end(self, c, t, wall, at, outcome, exact):
        self._log(t, wall, "FAULT_END", outcome)
        c.execute("UPDATE fault_event SET ended_ms = ?, outcome = ?, exact = MIN(exact, ?), "
                  "cleared_ms = COALESCE(cleared_ms, ?) WHERE cell_id = 1 AND ended_ms IS NULL",
                  (at, outcome, exact, at))

    def _w_epoch(self, c, t, wall, at, baseline, reason):
        seq = self._log(t, wall, "EPOCH", f"{reason} from {baseline}")
        c.execute("INSERT INTO serial_epoch (seq, baseline, reason) VALUES (?, ?, ?)", (seq, baseline, reason))

    def _w_gap(self, c, t, wall, at, first, last, reason):
        seq = self._log(t, wall, "GAP", f"{first}-{last} {reason}")
        c.execute("INSERT INTO part_gap SELECT ?, MAX(epoch), ?, ?, ?, ? FROM serial_epoch",
                  (seq, first, last, at, reason))

    def _w_part(self, c, t, wall, at, plc_serial, code_read, result, cycle, exact):
        epoch = c.execute("SELECT MAX(epoch) FROM serial_epoch").fetchone()[0]
        kind = c.execute("SELECT * FROM part_type WHERE code = ?", (code_read,)).fetchone()
        order = c.execute("SELECT o.*, p.ideal_ms FROM work_order o JOIN part_type p ON p.code = o.part_code "
                          "WHERE o.cell_id = 1 AND o.status = 'ACTIVE'").fetchone()
        reason = None
        if code_read is not None and kind is None:
            reason = "UNKNOWN_CODE"
        elif order is None:
            reason = "NO_ORDER"
        elif code_read is not None and code_read != order["part_code"]:
            reason = "WRONG_CODE"
        ideal = (kind or order or c.execute("SELECT default_ideal_ms AS ideal_ms FROM cell").fetchone())["ideal_ms"]
        ms = None if cycle is None else int(round(cycle * 1000))
        if ms is not None and not 1 <= ms <= 3600000:
            self._log(t, wall, "NOTE", f"BAD_CYCLE serial {plc_serial} {cycle}")
            ms = None
        seq = self._log(t, wall, "PART", str(plc_serial))
        c.execute("INSERT INTO part (seq, cell_id, epoch, plc_serial, serial, code_read, code, result, cycle_ms, "
                  "ideal_ms, done_ms, time_exact, order_id, no_order) VALUES (?, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                  (seq, epoch, plc_serial, f"FC-{epoch:03d}-{plc_serial:07d}", code_read,
                   kind["code"] if kind else None, result, ms, ideal, at, exact,
                   None if reason else order["order_id"], reason))


def _clean(x):
    """NaN never equals itself, so turn it into None before comparing reads."""
    return None if isinstance(x, float) and not math.isfinite(x) else x


def record_step(conn, action, at_ms, operator_id=None):
    """Called by the HMI when an operator confirms a recovery step of the open fault. Returns the step number."""
    with db.tx(conn, wait_s=5):
        f = conn.execute("SELECT seq FROM fault_event WHERE cell_id = 1 AND ended_ms IS NULL").fetchone()
        if f is None:
            raise ValueError("no open fault")
        n = conn.execute("SELECT COUNT(*) FROM recovery_step WHERE fault_seq = ?", (f["seq"],)).fetchone()[0] + 1
        conn.execute("INSERT INTO recovery_step (fault_seq, step_no, action, done_ms, operator_id) VALUES (?, ?, ?, ?, ?)",
                     (f["seq"], n, action, at_ms, operator_id))
        return n
