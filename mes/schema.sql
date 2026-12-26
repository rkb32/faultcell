-- faultcell production database, SQLite 3.35 or newer. README.md lists what changes on PostgreSQL and SQL Server.
-- *_ms = milliseconds since 1970-01-01 UTC on the recorder's clock, which never runs backwards.
-- event_log.seq gives the order of events. event_log.wall_ms keeps what the PC clock said at that moment.

-- ---------- Fixed lists ----------
CREATE TABLE cell (
    cell_id          INTEGER PRIMARY KEY,
    name             TEXT    NOT NULL UNIQUE,
    default_ideal_ms INTEGER NOT NULL CHECK (default_ideal_ms > 0)   -- used when the part type is not known
);
CREATE TABLE state_def  (state    INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE);
CREATE TABLE fault_def  (fault_id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE);
CREATE TABLE action_def (action   TEXT PRIMARY KEY);
CREATE TABLE part_type (
    code     INTEGER PRIMARY KEY CHECK (code > 0),
    name     TEXT    NOT NULL UNIQUE,
    ideal_ms INTEGER NOT NULL CHECK (ideal_ms > 0)
);
-- People are stored only as OP-001 and so on. The list of who is who stays outside this database.
CREATE TABLE operator (
    operator_id INTEGER PRIMARY KEY,
    alias       TEXT NOT NULL UNIQUE CHECK (alias GLOB 'OP-[0-9][0-9][0-9]')
);

-- ---------- Recorder ----------
CREATE TABLE recorder_run (
    run_id       INTEGER PRIMARY KEY,
    started_ms   INTEGER NOT NULL,
    last_poll_ms INTEGER NOT NULL,
    CHECK (last_poll_ms >= started_ms)
);
CREATE TABLE event_log (
    seq     INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id  INTEGER NOT NULL REFERENCES recorder_run (run_id),
    t_ms    INTEGER NOT NULL,       -- when the recorder noticed it
    wall_ms INTEGER NOT NULL,
    kind    TEXT    NOT NULL CHECK (kind IN ('STATE','FAULT','FAULT_CLEAR','FAULT_END','PART','GAP','EPOCH','NOTE')),
    detail  TEXT    NOT NULL
);
-- Events the database refused. Nothing the recorder saw is dropped without a trace.
CREATE TABLE rejected_event (
    id    INTEGER PRIMARY KEY,
    t_ms  INTEGER NOT NULL,
    event TEXT    NOT NULL,
    error TEXT    NOT NULL
);

CREATE TABLE state_history (
    seq        INTEGER PRIMARY KEY REFERENCES event_log (seq),
    cell_id    INTEGER NOT NULL REFERENCES cell (cell_id),
    state      INTEGER NOT NULL REFERENCES state_def (state),    -- 0 = not known
    started_ms INTEGER NOT NULL,
    ended_ms   INTEGER,
    CHECK (ended_ms IS NULL OR ended_ms >= started_ms)
);

CREATE TABLE fault_event (
    seq        INTEGER PRIMARY KEY REFERENCES event_log (seq),
    cell_id    INTEGER NOT NULL REFERENCES cell (cell_id),
    fault_id   INTEGER NOT NULL REFERENCES fault_def (fault_id),
    raised_ms  INTEGER NOT NULL,
    cleared_ms INTEGER,             -- alarm gone from the screen
    ended_ms   INTEGER,             -- machine back in EXECUTE, or a new fault took over
    outcome    TEXT CHECK (outcome IN ('RECOVERED','SUPERSEDED')),
    exact      INTEGER NOT NULL CHECK (exact IN (0, 1)),    -- 0 = start or end fell in a time we could not see
    CHECK (cleared_ms IS NULL OR cleared_ms >= raised_ms),
    CHECK (ended_ms IS NULL OR ended_ms >= raised_ms),
    CHECK ((ended_ms IS NULL AND outcome IS NULL) OR (ended_ms IS NOT NULL AND outcome IS NOT NULL))
);

CREATE TABLE recovery_step (
    step_id     INTEGER PRIMARY KEY,
    fault_seq   INTEGER NOT NULL REFERENCES fault_event (seq),
    step_no     INTEGER NOT NULL CHECK (step_no > 0),
    action      TEXT    NOT NULL REFERENCES action_def (action),
    done_ms     INTEGER NOT NULL,
    operator_id INTEGER REFERENCES operator (operator_id),
    UNIQUE (fault_seq, step_no)
);

-- ---------- Work orders ----------
CREATE TABLE work_order (
    order_id     INTEGER PRIMARY KEY,
    order_no     TEXT    NOT NULL UNIQUE CHECK (length(order_no) BETWEEN 1 AND 20),
    cell_id      INTEGER NOT NULL REFERENCES cell (cell_id),
    part_code    INTEGER NOT NULL REFERENCES part_type (code),
    qty          INTEGER NOT NULL CHECK (qty BETWEEN 1 AND 100000),
    status       TEXT    NOT NULL CHECK (status IN ('RELEASED','ACTIVE','CLOSED','CLOSED_SHORT')),
    created_ms   INTEGER NOT NULL,
    closed_ms    INTEGER,
    close_reason TEXT,
    UNIQUE (order_id, part_code),   -- target of the two-column foreign key in part
    CHECK ((status IN ('CLOSED','CLOSED_SHORT') AND closed_ms IS NOT NULL)
        OR (status IN ('RELEASED','ACTIVE') AND closed_ms IS NULL)),
    CHECK ((status = 'CLOSED_SHORT' AND close_reason IS NOT NULL AND length(close_reason) > 0)
        OR (status <> 'CLOSED_SHORT' AND close_reason IS NULL))
);
-- One row per message, with the reply that was sent, so a repeated message changes nothing.
CREATE TABLE order_message (
    message_id  TEXT PRIMARY KEY CHECK (length(message_id) BETWEEN 1 AND 64),
    received_ms INTEGER NOT NULL,
    body        TEXT NOT NULL,
    reply       TEXT NOT NULL
);

-- ---------- Parts ----------
-- The PLC counter restarts after a program download. Each restart opens a new epoch, so serials stay unique.
CREATE TABLE serial_epoch (
    epoch    INTEGER PRIMARY KEY,
    seq      INTEGER NOT NULL UNIQUE REFERENCES event_log (seq),
    baseline INTEGER NOT NULL CHECK (baseline >= 0),
    reason   TEXT    NOT NULL CHECK (reason IN ('FIRST_START','COUNTER_RESET'))
);
CREATE TABLE part (
    part_id    INTEGER PRIMARY KEY,
    seq        INTEGER NOT NULL UNIQUE REFERENCES event_log (seq),
    cell_id    INTEGER NOT NULL REFERENCES cell (cell_id),
    epoch      INTEGER NOT NULL REFERENCES serial_epoch (epoch),
    plc_serial INTEGER NOT NULL CHECK (plc_serial > 0),
    serial     TEXT    NOT NULL UNIQUE,
    code_read  INTEGER,                                 -- what the camera read, NULL = no read
    code       INTEGER REFERENCES part_type (code),     -- NULL = no read, or a code we do not make
    result     INTEGER NOT NULL CHECK (result IN (1, 2, 3)),    -- 1 good, 2 vision reject, 3 no read
    cycle_ms   INTEGER CHECK (cycle_ms IS NULL OR cycle_ms BETWEEN 1 AND 3600000),
    ideal_ms   INTEGER NOT NULL CHECK (ideal_ms > 0),   -- copied, so a new standard does not change old reports
    done_ms    INTEGER NOT NULL,
    time_exact INTEGER NOT NULL CHECK (time_exact IN (0, 1)),
    order_id   INTEGER REFERENCES work_order (order_id),
    no_order   TEXT CHECK (no_order IN ('NO_ORDER','WRONG_CODE','UNKNOWN_CODE')),
    UNIQUE (epoch, plc_serial),
    FOREIGN KEY (order_id, code) REFERENCES work_order (order_id, part_code),   -- wrong code cannot join an order
    CHECK ((result = 3 AND code_read IS NULL) OR (result <> 3 AND code_read IS NOT NULL)),
    CHECK (code IS NULL OR (code_read IS NOT NULL AND code = code_read)),
    CHECK (order_id IS NULL OR result = 3 OR code IS NOT NULL),
    CHECK ((order_id IS NULL AND no_order IS NOT NULL) OR (order_id IS NOT NULL AND no_order IS NULL))
);
-- Serials the PLC counted but the recorder never saw.
CREATE TABLE part_gap (
    seq          INTEGER PRIMARY KEY REFERENCES event_log (seq),
    epoch        INTEGER NOT NULL REFERENCES serial_epoch (epoch),
    first_serial INTEGER NOT NULL CHECK (first_serial > 0),
    last_serial  INTEGER NOT NULL,
    found_ms     INTEGER NOT NULL,
    reason       TEXT    NOT NULL CHECK (reason IN ('BETWEEN_POLLS','RECORDER_DOWN','PLC_LOST','QUEUE_FULL','BAD_DATA')),
    CHECK (last_serial >= first_serial)
);

-- ---------- Test station ----------
CREATE TABLE test_spec (
    spec_id   INTEGER PRIMARY KEY,
    code      INTEGER NOT NULL REFERENCES part_type (code),
    version   INTEGER NOT NULL CHECK (version > 0),
    max_fails INTEGER NOT NULL CHECK (max_fails BETWEEN 1 AND 5),   -- failed runs allowed per part
    UNIQUE (code, version)
);
CREATE TABLE test_limit (
    spec_id INTEGER NOT NULL REFERENCES test_spec (spec_id),
    step_no INTEGER NOT NULL CHECK (step_no > 0),
    name    TEXT    NOT NULL,
    unit    TEXT    NOT NULL,
    low     REAL,
    high    REAL,
    PRIMARY KEY (spec_id, step_no),
    UNIQUE (spec_id, name),
    CHECK (low IS NOT NULL OR high IS NOT NULL),
    CHECK (low IS NULL OR high IS NULL OR low <= high)
);
CREATE TABLE test_run (
    run_no       INTEGER PRIMARY KEY,
    part_id      INTEGER NOT NULL REFERENCES part (part_id),
    spec_id      INTEGER NOT NULL REFERENCES test_spec (spec_id),
    attempt      INTEGER NOT NULL CHECK (attempt > 0),
    operator_id  INTEGER REFERENCES operator (operator_id),
    stop_on_fail INTEGER NOT NULL CHECK (stop_on_fail IN (0, 1)),
    started_ms   INTEGER NOT NULL,
    ended_ms     INTEGER,
    result       TEXT CHECK (result IN ('PASS','FAIL','ABORTED')),
    note         TEXT,
    UNIQUE (part_id, attempt),
    CHECK (ended_ms IS NULL OR ended_ms >= started_ms),
    CHECK ((ended_ms IS NULL AND result IS NULL) OR (ended_ms IS NOT NULL AND result IS NOT NULL))
);
-- Limits are copied next to the value, so the CHECK below can prove the verdict.
CREATE TABLE test_result (
    run_no  INTEGER NOT NULL REFERENCES test_run (run_no),
    step_no INTEGER NOT NULL,
    value   REAL,                   -- NULL = the instrument gave no usable value, always a fail
    unit    TEXT    NOT NULL,
    low     REAL,
    high    REAL,
    passed  INTEGER NOT NULL CHECK (passed IN (0, 1)),
    PRIMARY KEY (run_no, step_no),
    CHECK (passed = CASE WHEN value IS NOT NULL AND (low IS NULL OR value >= low)
                              AND (high IS NULL OR value <= high) THEN 1 ELSE 0 END)
);

-- ---------- Shift calendar ----------
CREATE TABLE shift (
    shift_id INTEGER PRIMARY KEY,
    name     TEXT    NOT NULL UNIQUE,
    start_ms INTEGER NOT NULL,
    end_ms   INTEGER NOT NULL,
    CHECK (end_ms > start_ms)
);
CREATE TABLE planned_stop (
    stop_id  INTEGER PRIMARY KEY,
    shift_id INTEGER NOT NULL REFERENCES shift (shift_id),
    start_ms INTEGER NOT NULL,
    end_ms   INTEGER NOT NULL,
    reason   TEXT    NOT NULL,
    CHECK (end_ms > start_ms)
);

-- ---------- Indexes, each with its reason ----------
-- The machine is in one state at a time: at most one open row per cell.
CREATE UNIQUE INDEX ux_state_open ON state_history (cell_id) WHERE ended_ms IS NULL;
-- Only one fault can be waiting for recovery per cell.
CREATE UNIQUE INDEX ux_fault_open ON fault_event (cell_id) WHERE ended_ms IS NULL;
-- Only one order can run per cell.
CREATE UNIQUE INDEX ux_order_active ON work_order (cell_id) WHERE status = 'ACTIVE';
-- Only one test run per part can be open.
CREATE UNIQUE INDEX ux_test_open ON test_run (part_id) WHERE ended_ms IS NULL;
-- Shift reports look states up by time.
CREATE INDEX ix_state_time ON state_history (started_ms, ended_ms, state);
-- Downtime reports look faults up by time.
CREATE INDEX ix_fault_time ON fault_event (raised_ms, ended_ms, fault_id);
-- Shift reports count parts by finish time.
CREATE INDEX ix_part_done ON part (done_ms, result);
-- Closing an order counts its good parts after every part.
CREATE INDEX ix_part_order ON part (order_id, result);
-- Shift reports show missing serials by the time they were found.
CREATE INDEX ix_gap_found ON part_gap (found_ms);

-- ---------- Rules that need more than one row ----------
CREATE TRIGGER event_time_forward BEFORE INSERT ON event_log
WHEN NEW.t_ms < (SELECT t_ms FROM event_log ORDER BY seq DESC LIMIT 1)
BEGIN SELECT RAISE(ABORT, 'event time runs backwards'); END;

CREATE TRIGGER part_no_update BEFORE UPDATE ON part BEGIN SELECT RAISE(ABORT, 'part records are final'); END;
CREATE TRIGGER part_no_delete BEFORE DELETE ON part BEGIN SELECT RAISE(ABORT, 'part records are final'); END;
CREATE TRIGGER fault_no_delete BEFORE DELETE ON fault_event BEGIN SELECT RAISE(ABORT, 'fault records are final'); END;
CREATE TRIGGER result_no_update BEFORE UPDATE ON test_result BEGIN SELECT RAISE(ABORT, 'test results are final'); END;
CREATE TRIGGER result_no_delete BEFORE DELETE ON test_result BEGIN SELECT RAISE(ABORT, 'test results are final'); END;

CREATE TRIGGER step_inside_fault BEFORE INSERT ON recovery_step
WHEN NOT EXISTS (SELECT 1 FROM fault_event f WHERE f.seq = NEW.fault_seq AND NEW.done_ms >= f.raised_ms
                 AND (f.ended_ms IS NULL OR NEW.done_ms <= f.ended_ms))
BEGIN SELECT RAISE(ABORT, 'step is outside its fault'); END;

CREATE TRIGGER order_final BEFORE UPDATE ON work_order WHEN OLD.status IN ('CLOSED','CLOSED_SHORT')
BEGIN SELECT RAISE(ABORT, 'order is closed'); END;
CREATE TRIGGER part_needs_active_order BEFORE INSERT ON part
WHEN NEW.order_id IS NOT NULL AND (SELECT status FROM work_order WHERE order_id = NEW.order_id) <> 'ACTIVE'
BEGIN SELECT RAISE(ABORT, 'order is not active'); END;
CREATE TRIGGER order_close_at_qty AFTER INSERT ON part WHEN NEW.order_id IS NOT NULL AND NEW.result = 1
BEGIN
    UPDATE work_order SET status = 'CLOSED', closed_ms = NEW.done_ms
    WHERE order_id = NEW.order_id
      AND (SELECT COUNT(*) FROM part WHERE order_id = NEW.order_id AND result = 1) >= qty;
END;

CREATE TRIGGER limit_no_update BEFORE UPDATE ON test_limit
WHEN EXISTS (SELECT 1 FROM test_run WHERE spec_id = OLD.spec_id)
BEGIN SELECT RAISE(ABORT, 'spec is in use, add a new version'); END;
CREATE TRIGGER test_run_rules BEFORE INSERT ON test_run
BEGIN
    SELECT RAISE(ABORT, 'a run starts without a result') WHERE NEW.result IS NOT NULL;
    SELECT RAISE(ABORT, 'part is not good, or the spec is for another part')
    WHERE NOT EXISTS (SELECT 1 FROM part p JOIN test_spec s ON s.code = p.code
                      WHERE p.part_id = NEW.part_id AND s.spec_id = NEW.spec_id AND p.result = 1);
    SELECT RAISE(ABORT, 'part has already passed')
    WHERE EXISTS (SELECT 1 FROM test_run WHERE part_id = NEW.part_id AND result = 'PASS');
    SELECT RAISE(ABORT, 'no retest left')
    WHERE (SELECT COUNT(*) FROM test_run WHERE part_id = NEW.part_id AND result = 'FAIL')
          >= (SELECT max_fails FROM test_spec WHERE spec_id = NEW.spec_id);
END;
CREATE TRIGGER test_run_final BEFORE UPDATE ON test_run WHEN OLD.result IS NOT NULL
BEGIN SELECT RAISE(ABORT, 'test run is final'); END;
CREATE TRIGGER test_pass_needs_all BEFORE UPDATE ON test_run
WHEN NEW.result = 'PASS'
 AND (SELECT COUNT(*) FROM test_result WHERE run_no = NEW.run_no AND passed = 1)
     <> (SELECT COUNT(*) FROM test_limit WHERE spec_id = NEW.spec_id)
BEGIN SELECT RAISE(ABORT, 'PASS needs every step passed'); END;
CREATE TRIGGER result_uses_spec BEFORE INSERT ON test_result
WHEN NOT EXISTS (SELECT 1 FROM test_run r JOIN test_limit l ON l.spec_id = r.spec_id
                 WHERE r.run_no = NEW.run_no AND r.result IS NULL AND l.step_no = NEW.step_no
                   AND l.unit = NEW.unit AND l.low IS NEW.low AND l.high IS NEW.high)
BEGIN SELECT RAISE(ABORT, 'limits differ from the spec, or the run is closed'); END;

CREATE TRIGGER shift_no_overlap BEFORE INSERT ON shift
WHEN EXISTS (SELECT 1 FROM shift s WHERE s.start_ms < NEW.end_ms AND s.end_ms > NEW.start_ms)
BEGIN SELECT RAISE(ABORT, 'shifts overlap'); END;
CREATE TRIGGER stop_rules BEFORE INSERT ON planned_stop
WHEN NOT EXISTS (SELECT 1 FROM shift s WHERE s.shift_id = NEW.shift_id
                 AND NEW.start_ms >= s.start_ms AND NEW.end_ms <= s.end_ms)
  OR EXISTS (SELECT 1 FROM planned_stop p WHERE p.start_ms < NEW.end_ms AND p.end_ms > NEW.start_ms)
BEGIN SELECT RAISE(ABORT, 'planned stop is outside its shift or overlaps another'); END;

-- ---------- Fixed data ----------
INSERT INTO cell VALUES (1, 'faultcell', 10000);
INSERT INTO state_def VALUES (0,'UNKNOWN'),(1,'CLEARING'),(2,'STOPPED'),(4,'IDLE'),(6,'EXECUTE'),(7,'STOPPING'),
    (8,'ABORTING'),(9,'ABORTED'),(15,'RESETTING');
INSERT INTO fault_def VALUES (1,'ESTOP'),(2,'GATE'),(3,'BREAKER'),(4,'FOLLOWING'),(5,'OVERTRAVEL'),(6,'HOME_FAILED'),
    (7,'SAFETY_RELAY'),(8,'ROBOT_FAULT'),(9,'ROBOT_TIMEOUT'),(10,'PART_DROPPED'),(11,'VISION_TIMEOUT'),
    (12,'VISION_NO_READ'),(13,'ROBOT_NOT_AT_HOME'),(14,'DRIVE_FAULT'),(99,'UNLISTED');
