# Production database and test station

Records every part, state, fault and test of the cell in SQL, and reports OEE, downtime and part history from it.
What the recorder could not see is stored as unknown time or missing serials, and shown in the shift report.

**Recorded a real run on TwinCAT 3.1** (usermode runtime, simulated axis) on 2026-12-25: part counts matched the PLC's
own counters, and both faults were stored with every recovery step (`python tc_record.py --db run.db`, result in
`../commissioning/results/mes_twincat.json`). The camera reads a different label on each pallet, so the adapter records
all labels 10000 to 19999 as product 101. Test station values are typed in; there is no test hardware.
Not connected to Ignition, a real MES or LabVIEW.

| File | Job |
|---|---|
| `schema.sql` | tables, constraints, triggers, indexes with a reason each |
| `reports.sql` | OEE, Pareto, downtime per hour, time to recover, trace of one serial. Definitions are in the comments |
| `recorder.py` | polls tags through `read(names) -> dict` and writes what changed |
| `orders.py` | work order messages: download, activate, close, status |
| `station.py` | test sequence, limits, retest rules, report per serial, TCP/JSON server |
| `simshift.py` | a seeded simulated day, and the list of what really happened |
| `LABVIEW.md` | message format and plan for a LabVIEW client. No VI exists |

## Run

Python 3.13 and pytest, nothing else. From this folder:

```
python simshift.py 1
python -m pytest -q tests
```

`test_negative.py` and `test_reports.py` can run at the same time in two windows. Together the tests take about a minute.

## Results (2026-12-24, on the PC)

- 60 of 60 tests passed.
- Every report number matched a second calculation on three simulated days. It counts second by second from the
  simulator's own list and never opens the database.
- 13 planted defects (removed constraints, a broken restart, a swapped limit, wrong report formulas and others) were all caught.

Simulated day, seed 1:

| Shift | Availability | Performance | Quality | First pass | OEE | Missing parts |
|---|---|---|---|---|---|---|
| A, production | 72.2% | 88.7% | 93.3% | 91.8% | 59.8% | 28 |
| B, nothing made | 0.0% | 0.0% | n/a | n/a | 0.0% | 0 |
| C, recorder off | n/a | n/a | n/a | n/a | n/a | unknown |

The 28 missing parts were made during six simulated minutes without a PLC link.

## What it survives

| Problem | What happens |
|---|---|
| Database locked | polling goes on, rows wait in memory and are written later with their real times |
| Database locked for too long | recording stops when the queue is full. Unknown time and missing serials are reported |
| Killed in the middle of a write | the unfinished transaction disappears, the part is recorded after the restart |
| Recorder restarted | continues from the database. The newest part is still in the tags, older ones become a reported gap |
| PLC link lost | time becomes UNKNOWN from the last good read. A fault that ended unseen is left out of the mean time to recover |
| PC clock changed | durations stay right, the change is logged |
| PLC part counter reset | a new epoch starts, so serials stay unique |
| Tags changing while they are read | a part is accepted only after two equal reads in a row |

## Limits

- The crash test kills the program. Nobody has pulled a power plug. `synchronous = FULL` is set for that case.
- Something shorter than one poll can be missed, for example a fault that clears and returns. A PLC event counter would fix that.
- The SQL and the second calculation have the same author, so a wrong definition would be wrong in both.
- The PLC must provide the `Part.*` tags, and someone has to write the `read` function for OPC UA or ADS.
- Recovery actions are loaded from `alarms.json` when the database is created. Later actions must be added to `action_def`.
- The TCP server has no login or encryption. It listens on the local PC only by default.

## Other databases (not tried)

| SQLite | PostgreSQL | SQL Server |
|---|---|---|
| `INTEGER PRIMARY KEY`, `AUTOINCREMENT` | `BIGINT GENERATED ALWAYS AS IDENTITY` | `BIGINT IDENTITY` |
| `INTEGER` for times | `BIGINT` | `BIGINT` |
| two-argument `MIN`, `MAX` | `LEAST`, `GREATEST` | `LEAST`, `GREATEST` (2022), else `CASE` |
| `GLOB 'OP-[0-9][0-9][0-9]'` | `~ '^OP-[0-9]{3}$'` | `LIKE 'OP-[0-9][0-9][0-9]'` |
| `a IS b` for values that may be NULL | `IS NOT DISTINCT FROM` | `IS NOT DISTINCT FROM` (2022) |
| `RAISE(ABORT, ...)` in triggers | trigger function with `RAISE EXCEPTION` | `THROW` in an `AFTER` or `INSTEAD OF` trigger on `inserted` |
| `BEGIN IMMEDIATE` | one writer, or `SELECT ... FOR UPDATE` on the order | `UPDLOCK, HOLDLOCK` on the order |
| `WITH RECURSIVE` | same | `WITH`, plus `OPTION (MAXRECURSION 0)` on the query that uses the view |
| `LIMIT 1` | same | `TOP 1` |
| `||` for text | same | `CONCAT` |

Partial unique indexes (`WHERE ended_ms IS NULL`) exist in all three; SQL Server calls them filtered indexes.
