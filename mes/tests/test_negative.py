"""Plants one defect at a time and expects the matching check to notice it. A check that stays green is worthless."""
import re
import threading

import pytest

import db
import orders
from recorder import Recorder
from simshift import simulate
from station import Client, Server
from test_orders_station import check_idempotent, check_limits, check_wrong_code
from test_recorder import Rig, check_clock, check_crash, check_restart, check_torn_read
from test_reports import check_reports


def cut(text, old, new="", count=1):
    assert text.count(old) >= 1, "the defect could not be planted"
    return text.replace(old, new, count)


def check_no_duplicate(tmp, schema=db.SCHEMA):
    g = Rig(tmp, schema=schema)
    g.step(), g.step(make=1)
    g.r._add("part", g.r._now(), 0, g.r._now(), 1, 101, 1, 12.0, 1)     # the same serial a second time
    g.step()
    assert g.serials() == [1]
    assert g.rows("SELECT COUNT(*) FROM rejected_event") == [(1,)]      # refused, and the refusal is on record


def test_duplicate_is_refused(tmp_path):
    check_no_duplicate(tmp_path)


def test_defect_unique_serial_removed(tmp_path):
    bad = cut(cut(db.SCHEMA, "serial     TEXT    NOT NULL UNIQUE,", "serial     TEXT    NOT NULL,"),
              "    UNIQUE (epoch, plc_serial),\n")
    with pytest.raises(AssertionError):
        check_no_duplicate(tmp_path, bad)


def test_defect_order_code_key_removed(tmp_path):
    bad = re.sub(r"    FOREIGN KEY \(order_id, code\).*\n", "", db.SCHEMA)
    assert bad != db.SCHEMA
    with pytest.raises(AssertionError, match="joined the order"):
        check_wrong_code(tmp_path, bad)


def test_defect_restart_forgets_the_last_serial(tmp_path):
    class Forgets(Recorder):
        def _load(self, c):
            super()._load(c)
            self.serial = None
    with pytest.raises(AssertionError):
        check_restart(tmp_path, Forgets)


def test_defect_gap_not_reported(tmp_path):
    class Hides(Recorder):
        def _add(self, *event):
            if event[0] != "gap":
                super()._add(*event)
    with pytest.raises(AssertionError):
        check_restart(tmp_path, Hides)


def test_defect_wall_clock_used_for_durations(tmp_path):
    class Wall(Recorder):
        def _now(self):
            return self._wall_ms()
    with pytest.raises(AssertionError):
        check_clock(tmp_path, Wall)


def test_defect_single_read(tmp_path):
    class Once(Recorder):
        def _stable(self, v):
            return v
    with pytest.raises(AssertionError):
        check_torn_read(tmp_path, Once)


def test_defect_no_transaction(tmp_path):
    with pytest.raises(AssertionError):
        check_crash(tmp_path, "autocommit")


def test_defect_message_log_ignored(tmp_path):
    def forgets(c, m, now):
        c.execute("DELETE FROM order_message")
        return orders.handle(c, m, now)
    with pytest.raises(AssertionError):
        check_idempotent(tmp_path, forgets)


def test_defect_limit_swapped(tmp_path):
    g = Rig(tmp_path)
    g.c.execute("UPDATE test_limit SET low = high, high = low WHERE name = 'leak'")     # a maximum became a minimum
    g.step()
    for _ in range(4):
        g.step(make=1)
    with Server(g.path, tmp_path / "r", port=0) as srv:
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        k = Client(srv.server_address[1])
        with pytest.raises(AssertionError):
            check_limits(k)
        k.close()
        srv.shutdown()


REPORT_DEFECTS = {
    "break counted as run time": ("           WHERE p.start_ms < x.b AND p.end_ms > x.a), 0)) AS ms", "           WHERE 0), 0)) AS ms"),
    "fault booked to its first hour only": ("ON f.raised_ms < h + 3600000 AND f.end_ms > h",
                                            "ON f.raised_ms < h + 3600000 AND f.raised_ms >= h"),
    "first attempt taken as final": ("ORDER BY r.attempt DESC LIMIT 1", "ORDER BY r.attempt LIMIT 1"),
    "superseded faults in the mean": ("AVG(CASE WHEN outcome = 'RECOVERED' AND exact = 1", "AVG(CASE WHEN exact = 1"),
}


@pytest.mark.parametrize("name", REPORT_DEFECTS)
def test_defect_in_report(tmp_path, name):
    c, truth = simulate(tmp_path / "mes.db", 1, reports=cut(db.REPORTS, *REPORT_DEFECTS[name]), report_dir=tmp_path / "r")
    try:
        with pytest.raises(AssertionError):
            check_reports(c, truth)
    finally:
        c.close()
