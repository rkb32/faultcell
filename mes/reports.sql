-- Report views. MIN(a, b) and MAX(a, b) with two arguments pick the smaller or larger value (LEAST/GREATEST elsewhere).
-- Every interval is half open: a part finished exactly at the end of a shift belongs to the next shift.

-- How far the recorder has got. An open state or fault counts up to here, never into the future.
CREATE VIEW v_known AS SELECT MAX(last_poll_ms) AS until_ms FROM recorder_run;

-- Shifts that have started. A running shift is reported up to now.
CREATE VIEW v_shift AS
SELECT s.shift_id, s.name, s.start_ms, MIN(s.end_ms, k.until_ms) AS end_ms
FROM shift s CROSS JOIN v_known k WHERE s.start_ms < k.until_ms;

-- Time in each state per shift, without planned stops.
CREATE VIEW v_shift_state AS
WITH x AS (
    SELECT s.shift_id, h.state, MAX(h.started_ms, s.start_ms) AS a,
           MIN(COALESCE(h.ended_ms, k.until_ms), s.end_ms) AS b
    FROM v_shift s CROSS JOIN v_known k
    JOIN state_history h ON h.started_ms < s.end_ms AND COALESCE(h.ended_ms, k.until_ms) > s.start_ms
)
SELECT x.shift_id, x.state, SUM(x.b - x.a - COALESCE((
           SELECT SUM(MIN(p.end_ms, x.b) - MAX(p.start_ms, x.a)) FROM planned_stop p
           WHERE p.start_ms < x.b AND p.end_ms > x.a), 0)) AS ms
FROM x GROUP BY x.shift_id, x.state;

-- One row per part with its verdict from the test station. Aborted runs do not count.
CREATE VIEW v_part_quality AS
SELECT p.part_id, p.serial, p.done_ms, p.result, p.ideal_ms,
       CASE WHEN p.result = 1 AND COALESCE((SELECT r.result FROM test_run r WHERE r.part_id = p.part_id
            AND r.result IN ('PASS','FAIL') ORDER BY r.attempt DESC LIMIT 1), 'PASS') = 'PASS'
            THEN 1 ELSE 0 END AS good,
       CASE WHEN p.result = 1 AND COALESCE((SELECT r.result FROM test_run r WHERE r.part_id = p.part_id
            AND r.result IN ('PASS','FAIL') ORDER BY r.attempt LIMIT 1), 'PASS') = 'PASS'
            THEN 1 ELSE 0 END AS first_good
FROM part p;

-- OEE per shift. Definitions:
--   planned      shift length minus planned stops
--   unknown      planned time when the recorder or the PLC link was down
--   availability EXECUTE time / (planned - unknown)
--   performance  sum of ideal cycle times of all finished parts / EXECUTE time (above 1 = ideal time is set too slow)
--   quality      good parts / all finished parts, after any retest
--   first pass   parts good at the first attempt / all finished parts
--   oee          availability * performance * quality; 0 when nothing was made, NULL when nothing was recorded
CREATE VIEW v_shift_oee AS
WITH b AS (
    SELECT s.shift_id, s.name,
        s.end_ms - s.start_ms - COALESCE((SELECT SUM(MIN(p.end_ms, s.end_ms) - p.start_ms) FROM planned_stop p
            WHERE p.shift_id = s.shift_id AND p.start_ms < s.end_ms), 0) AS planned_ms,
        COALESCE((SELECT SUM(ms) FROM v_shift_state t WHERE t.shift_id = s.shift_id AND t.state <> 0), 0) AS recorded_ms,
        COALESCE((SELECT ms FROM v_shift_state t WHERE t.shift_id = s.shift_id AND t.state = 6), 0) AS run_ms,
        (SELECT COUNT(*) FROM part q WHERE q.done_ms >= s.start_ms AND q.done_ms < s.end_ms) AS total,
        (SELECT COALESCE(SUM(good), 0) FROM v_part_quality q WHERE q.done_ms >= s.start_ms AND q.done_ms < s.end_ms) AS good,
        (SELECT COALESCE(SUM(first_good), 0) FROM v_part_quality q
            WHERE q.done_ms >= s.start_ms AND q.done_ms < s.end_ms) AS first_good,
        (SELECT COALESCE(SUM(ideal_ms), 0) FROM part q WHERE q.done_ms >= s.start_ms AND q.done_ms < s.end_ms) AS ideal_ms,
        (SELECT COALESCE(SUM(last_serial - first_serial + 1), 0) FROM part_gap g
            WHERE g.found_ms >= s.start_ms AND g.found_ms < s.end_ms) AS missing
    FROM v_shift s
)
SELECT shift_id, name, planned_ms, planned_ms - recorded_ms AS unknown_ms, run_ms, total, good, first_good, missing,
    1.0 * run_ms / NULLIF(recorded_ms, 0) AS availability,
    1.0 * ideal_ms / NULLIF(run_ms, 0)    AS performance,
    1.0 * good / NULLIF(total, 0)         AS quality,
    1.0 * first_good / NULLIF(total, 0)   AS first_pass_yield,
    CASE WHEN recorded_ms = 0 THEN NULL WHEN total = 0 THEN 0.0
         ELSE 1.0 * ideal_ms * good / total / recorded_ms END AS oee
FROM b;

-- Downtime of a fault = from the fault until EXECUTE, or until another fault took over. No time is counted twice.
CREATE VIEW v_fault AS
SELECT f.seq, f.fault_id, d.name, f.raised_ms, COALESCE(f.ended_ms, k.until_ms) AS end_ms, f.outcome, f.exact
FROM fault_event f JOIN fault_def d ON d.fault_id = f.fault_id CROSS JOIN v_known k;

-- Pareto per shift, without planned stops. A fault that crosses a shift change is split between the shifts.
CREATE VIEW v_pareto AS
WITH x AS (
    SELECT s.shift_id, f.fault_id, f.name, MAX(f.raised_ms, s.start_ms) AS a, MIN(f.end_ms, s.end_ms) AS b,
           CASE WHEN f.raised_ms >= s.start_ms THEN 1 ELSE 0 END AS started
    FROM v_shift s JOIN v_fault f ON f.raised_ms < s.end_ms AND f.end_ms > s.start_ms
), t AS (
    SELECT shift_id, fault_id, name, SUM(started) AS events, SUM(x.b - x.a - COALESCE((
               SELECT SUM(MIN(p.end_ms, x.b) - MAX(p.start_ms, x.a)) FROM planned_stop p
               WHERE p.start_ms < x.b AND p.end_ms > x.a), 0)) AS down_ms
    FROM x GROUP BY shift_id, fault_id, name
)
SELECT shift_id, fault_id, name, events, down_ms,
       1.0 * down_ms / NULLIF(SUM(down_ms) OVER (PARTITION BY shift_id), 0) AS share,
       1.0 * SUM(down_ms) OVER (PARTITION BY shift_id ORDER BY down_ms DESC, fault_id
                                ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)
           / NULLIF(SUM(down_ms) OVER (PARTITION BY shift_id), 0) AS cumulative
FROM t;

-- Downtime per clock hour (UTC), so a long fault is not booked to the hour it started in. Planned stops are included.
CREATE VIEW v_down_hour AS
WITH RECURSIVE hour (h) AS (
    SELECT MIN(raised_ms) / 3600000 * 3600000 FROM fault_event
    UNION ALL
    SELECT h + 3600000 FROM hour WHERE h + 3600000 < (SELECT MAX(end_ms) FROM v_fault)
)
SELECT h AS hour_ms, f.fault_id, f.name, SUM(MIN(f.end_ms, h + 3600000) - MAX(f.raised_ms, h)) AS down_ms
FROM hour JOIN v_fault f ON f.raised_ms < h + 3600000 AND f.end_ms > h
GROUP BY h, f.fault_id, f.name;

-- Mean time to recover: only faults that ended in EXECUTE with both ends seen. The others are counted, not hidden.
CREATE VIEW v_mttr AS
SELECT fault_id, name,
    SUM(CASE WHEN outcome = 'RECOVERED' AND exact = 1 THEN 1 ELSE 0 END) AS recovered,
    AVG(CASE WHEN outcome = 'RECOVERED' AND exact = 1 THEN 1.0 * (end_ms - raised_ms) END) AS mttr_ms,
    MAX(CASE WHEN outcome = 'RECOVERED' AND exact = 1 THEN end_ms - raised_ms END) AS worst_ms,
    SUM(CASE WHEN outcome = 'SUPERSEDED' THEN 1 ELSE 0 END) AS superseded,
    SUM(CASE WHEN outcome = 'RECOVERED' AND exact = 0 THEN 1 ELSE 0 END) AS not_seen,
    SUM(CASE WHEN outcome IS NULL THEN 1 ELSE 0 END) AS still_open
FROM v_fault GROUP BY fault_id, name;

-- Everything known about one serial: SELECT * FROM v_trace WHERE serial = ? ORDER BY t_ms, rank;
-- The cell holds one part at a time, so a part is in it from the previous part's finish to its own.
CREATE VIEW v_trace AS
WITH w AS (
    SELECT p.*, COALESCE((SELECT q.done_ms FROM part q WHERE q.epoch = p.epoch AND q.plc_serial = p.plc_serial - 1),
                         p.done_ms - COALESCE(p.cycle_ms, 0)) AS from_ms
    FROM part p
)
SELECT w.serial, f.raised_ms AS t_ms, 1 AS rank, 'FAULT' AS what, f.name AS detail
FROM w JOIN v_fault f ON f.raised_ms < w.done_ms AND f.end_ms > w.from_ms
UNION ALL
SELECT w.serial, r.done_ms, 2, 'RECOVERY_STEP', r.step_no || ' ' || r.action || COALESCE(' ' || o.alias, '')
FROM w JOIN v_fault f ON f.raised_ms < w.done_ms AND f.end_ms > w.from_ms
JOIN recovery_step r ON r.fault_seq = f.seq LEFT JOIN operator o ON o.operator_id = r.operator_id
UNION ALL
SELECT w.serial, w.done_ms, 3, 'MADE',
       CASE w.result WHEN 1 THEN 'GOOD' WHEN 2 THEN 'VISION_REJECT' ELSE 'NO_READ' END
       || ' code ' || COALESCE(CAST(w.code_read AS TEXT), '-') || ', order ' || COALESCE(o.order_no, w.no_order)
       || CASE WHEN w.time_exact = 0 THEN ', time not exact' ELSE '' END
FROM w LEFT JOIN work_order o ON o.order_id = w.order_id
UNION ALL
SELECT w.serial, r.started_ms, 4, 'TEST_START', 'attempt ' || r.attempt || COALESCE(' ' || o.alias, '')
FROM w JOIN test_run r ON r.part_id = w.part_id LEFT JOIN operator o ON o.operator_id = r.operator_id
UNION ALL
SELECT w.serial, COALESCE(r.ended_ms, r.started_ms), 5, 'TEST_STEP',
       'attempt ' || r.attempt || ' ' || l.name || ' ' || COALESCE(CAST(t.value AS TEXT), 'no value') || ' ' || t.unit
       || CASE t.passed WHEN 1 THEN ' pass' ELSE ' FAIL' END
FROM w JOIN test_run r ON r.part_id = w.part_id JOIN test_result t ON t.run_no = r.run_no
JOIN test_limit l ON l.spec_id = r.spec_id AND l.step_no = t.step_no
UNION ALL
SELECT w.serial, r.ended_ms, 6, 'TEST_END', 'attempt ' || r.attempt || ' ' || r.result || COALESCE(' ' || r.note, '')
FROM w JOIN test_run r ON r.part_id = w.part_id WHERE r.ended_ms IS NOT NULL;

-- Order progress.
CREATE VIEW v_order AS
SELECT o.order_no, o.part_code, o.qty, o.status, o.close_reason,
    (SELECT COUNT(*) FROM part p WHERE p.order_id = o.order_id AND p.result = 1) AS good,
    (SELECT COUNT(*) FROM part p WHERE p.order_id = o.order_id AND p.result <> 1) AS scrap
FROM work_order o;
