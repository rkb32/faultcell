"""Records a real run of the cell into the production database, then checks the rows against the PLC's own counters.

The recorder polls the PLC while the drill's operator runs the cell: production, a gate fault and an unreadable label,
both recovered by following alarms.json. Every recovery step is stored against its fault.
Usage, on the TwinCAT machine:  python tc_record.py --db run.db
On the PC test build:           python tc_record.py --db run.db --so ~/faultcell-tools/cell.so
"""
import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "drill"), str(ROOT / "mes")]

import db                                                        # noqa: E402
import orders                                                    # noqa: E402
from drill import ALARM_TIMEOUT, START_UP, Operator, inject, wait_running  # noqa: E402
from recorder import Recorder, record_step                       # noqa: E402
from station import Station                                      # noqa: E402

PRODUCT = 101
LABELS = range(10000, 20000)   # the camera reads one label per pallet: all of them are this product


class Watched:
    """A PLC that is recorded while time passes. Same read, write and run as the drill expects."""

    def __init__(self, plc, path, mono, wall):
        self.plc, self.enums, self.elapsed, self.labels = plc, plc.enums, 0.0, {}
        self.recorder = Recorder(path, self.tags, mono=mono or (lambda: self.elapsed),
                                 wall=wall or (lambda: time.time() + self.elapsed))
        self.read, self.write = plc.read, plc.write

    def tags(self, names):
        values = {name: self.plc.read(name) for name in names}
        label = values.get("Part.nCode")
        if label in LABELS:
            self.labels[values["Part.nSerial"]] = label
            values["Part.nCode"] = PRODUCT
        return values

    def run(self, seconds):
        for _ in range(max(1, round(seconds / 0.05))):
            step = min(0.05, seconds)
            self.plc.run(step)
            self.elapsed += step
            self.recorder.poll()


def setup(path, now_ms, alarms):
    c = db.create(path)
    c.execute("INSERT INTO part_type VALUES (?, 'pallet', 9000)", (PRODUCT,))
    c.execute("INSERT INTO operator VALUES (1, 'OP-001')")
    c.executemany("INSERT OR IGNORE INTO action_def VALUES (?)", [("HMI_RESET",), ("HMI_START",)])  # after every fault
    c.execute("INSERT INTO test_spec VALUES (1, ?, 1, 2)", (PRODUCT,))
    c.executemany("INSERT INTO test_limit VALUES (1, ?, ?, ?, ?, ?)",
                  [(1, "insulation", "MOhm", 100.0, None), (2, "leak", "Pa/s", None, 5.0), (3, "torque", "Nm", 4.5, 5.5)])
    c.execute("INSERT INTO shift (name, start_ms, end_ms) VALUES ('run', ?, ?)", (now_ms - 1000, now_ms + 3_600_000))
    for i, msg in enumerate(({"type": "DOWNLOAD", "order_no": "WO-1", "part_code": PRODUCT, "qty": 100},
                             {"type": "ACTIVATE", "order_no": "WO-1"})):
        reply = orders.handle(c, {"message_id": f"m{i}", **msg}, now_ms)
        assert reply["ok"], reply
    return c


def session(plc, path, report_dir, mono=None, wall=None, production_s=60.0):
    alarms = json.loads((ROOT / "alarms.json").read_text(encoding="utf-8"))
    c = setup(path, int((wall or time.time)() * 1000), alarms)
    cell = Watched(plc, path, mono, wall)
    op = Operator(cell)
    cell.run(0.5)
    for step in START_UP:
        op.do(step)
    assert wait_running(cell, op, 2), "production did not start"
    cell.run(production_s)
    for fault in ("GATE", "VISION_NO_READ"):
        inject(cell, fault)
        waited = 0.0
        while not cell.read("Hmi.nFirstOut") and waited < ALARM_TIMEOUT:
            cell.run(0.05)
            waited += 0.05
        number = cell.read("Hmi.nFirstOut")
        assert number, f"no alarm for {fault}"
        op.settle()
        for step in alarms[str(number)]["steps"] + ["HMI_RESET", "HMI_START"]:
            if c.execute("SELECT 1 FROM fault_event WHERE ended_ms IS NULL").fetchone():
                record_step(c, step, cell.recorder._now(), 1)   # the operator confirms it, then does it
            op.do(step)
        assert wait_running(cell, op, 2), f"not running again after {fault}"
        cell.run(production_s / 2)
    plc.write("Hmi.xCmdStop", True)
    cell.run(10.0)
    counters = {name: plc.read(f"Hmi.{name}") for name in ("nGood", "nReject", "nNoRead")}
    cell.recorder.close()

    stored = dict(c.execute("SELECT result, COUNT(*) FROM part GROUP BY result").fetchall())
    serial = c.execute("SELECT serial FROM part WHERE result = 1 ORDER BY plc_serial LIMIT 1").fetchone()[0]
    station = Station(path, report_dir, now=lambda: cell.recorder._now())
    run = station.begin(serial, "OP-001")["run"]
    for number, value in enumerate((500.0, 1.2, 5.0), 1):   # no test hardware: typed-in passing values
        station.result(run, number, value)
    verdict = station.finish(run)["result"]
    station.c.close()
    result = {
        "plc": counters,
        "database": {"nGood": stored.get(1, 0), "nReject": stored.get(2, 0), "nNoRead": stored.get(3, 0)},
        "missing": c.execute("SELECT COUNT(*) FROM part_gap").fetchone()[0],
        "rejected_rows": c.execute("SELECT COUNT(*) FROM rejected_event").fetchone()[0],
        "no_order": c.execute("SELECT COUNT(*) FROM part WHERE order_id IS NULL AND result != 3").fetchone()[0],
        "faults": [{"fault": r["name"], "outcome": r["outcome"],
                    "seconds": round((r["ended_ms"] - r["raised_ms"]) / 1000, 1), "steps": r["steps"]}
                   for r in c.execute("SELECT d.name, f.outcome, f.raised_ms, f.ended_ms, (SELECT COUNT(*) FROM "
                                      "recovery_step s WHERE s.fault_seq = f.seq) AS steps FROM fault_event f "
                                      "JOIN fault_def d ON d.fault_id = f.fault_id ORDER BY f.raised_ms")],
        "traced": {"serial": serial, "test": verdict,
                   "rows": [f"{r['what']} {r['detail']}" for r in
                            c.execute("SELECT * FROM v_trace WHERE serial = ? ORDER BY t_ms, rank", (serial,))]},
    }
    result["match"] = (result["plc"] == result["database"] and not result["missing"] and not result["rejected_rows"]
                       and not result["no_order"] and [f["outcome"] for f in result["faults"]] == ["RECOVERED"] * 2)
    c.close()
    return result


def main():
    args = argparse.ArgumentParser()
    args.add_argument("--db", required=True)
    args.add_argument("--so", help="run on the PC test build instead of TwinCAT")
    opts = args.parse_args()
    reports = str(Path(opts.db).with_suffix("")) + "_reports"
    Path(reports).mkdir(exist_ok=True)
    if opts.so:
        from plc import LocalPlc
        result = session(LocalPlc(opts.so, ROOT / "plc/types.st"), opts.db, reports)
    else:
        from tc_drill import TwinCatPlc
        plc = TwinCatPlc(ROOT / "plc/types.st")
        plc.reset()
        result = session(plc, opts.db, reports, mono=time.monotonic, wall=time.time)
    print(json.dumps(result, indent=1))
    sys.exit(0 if result["match"] else 1)


if __name__ == "__main__":
    main()
