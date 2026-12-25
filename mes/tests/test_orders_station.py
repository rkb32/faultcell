"""Work orders, test station and the TCP interface."""
import json
import socket
import sqlite3
import threading

import pytest

import db
import orders
from simshift import setup as new_db
from station import Client, Server, Station
from test_recorder import Rig

GOOD = [500.0, 2.0, 5.0]        # insulation MOhm, leak Pa/s, torque Nm


def msg(c, mid, type_, no="WO-1", **kw):
    return orders.handle(c, {"message_id": mid, "type": type_, "order_no": no, **kw}, 1000)


def check_idempotent(tmp, handle=orders.handle):
    c = new_db(tmp / "mes.db")
    m = {"message_id": "m1", "type": "DOWNLOAD", "order_no": "WO-1", "part_code": 101, "qty": 5}
    first, second = handle(c, m, 1), handle(c, m, 2)
    assert first["ok"] and first == second
    assert c.execute("SELECT COUNT(*) FROM work_order").fetchone()[0] == 1
    assert handle(c, dict(m, qty=9), 3)["error"] == "MESSAGE_ID_REUSED"
    assert c.execute("SELECT qty FROM work_order").fetchone()[0] == 5


def test_same_message_twice(tmp_path):
    check_idempotent(tmp_path)


def test_order_refusals(tmp_path):
    c = new_db(tmp_path / "mes.db")
    assert msg(c, "1", "DOWNLOAD", part_code=555, qty=5)["error"] == "UNKNOWN_PART_CODE"
    assert msg(c, "2", "DOWNLOAD", part_code=101, qty="5")["error"] == "BAD_MESSAGE"
    assert msg(c, "3", "DOWNLOAD", part_code=101, qty=0)["error"] == "REFUSED_BY_DATABASE"
    assert msg(c, "4", "DOWNLOAD", part_code=101)["error"] == "BAD_MESSAGE"
    assert msg(c, "5", "ACTIVATE")["error"] == "UNKNOWN_ORDER"
    assert msg(c, "6", "DOWNLOAD", part_code=101, qty=5)["ok"]
    assert msg(c, "7", "DOWNLOAD", part_code=101, qty=5)["error"] == "ORDER_EXISTS"
    assert msg(c, "8", "DOWNLOAD", "WO-2", part_code=102, qty=5)["ok"] and msg(c, "9", "ACTIVATE")["ok"]
    assert msg(c, "10", "ACTIVATE", "WO-2")["error"] == "OTHER_ORDER_ACTIVE"
    assert orders.handle(c, {"type": "STATUS"}, 1)["error"] == "BAD_MESSAGE"
    assert c.execute("SELECT COUNT(*) FROM work_order").fetchone()[0] == 2


def check_wrong_code(tmp, schema=db.SCHEMA):
    """The recorder books a wrong part to no order, and the database refuses it even if the program tried."""
    g = Rig(tmp, schema=schema)
    assert msg(g.c, "1", "DOWNLOAD", part_code=101, qty=2)["ok"] and msg(g.c, "2", "ACTIVATE")["ok"]
    assert orders.accepts(g.c, 101) == (True, "OK") and orders.accepts(g.c, 102) == (False, "WRONG_CODE")
    g.step()
    g.step(make=1, Part_nCode=102)
    g.step(make=1, Part_nCode=999)
    g.step(make=1, Part_nCode=0, Part_nResult=3)
    assert g.rows("SELECT no_order, order_id FROM part") == [("WRONG_CODE", None), ("UNKNOWN_CODE", None), (None, 1)]
    assert msg(g.c, "3", "STATUS")["good"] == 0 and msg(g.c, "4", "STATUS")["scrap"] == 1
    sql = ("INSERT INTO part (seq, cell_id, epoch, plc_serial, serial, code_read, code, result, ideal_ms, done_ms, "
           "time_exact, order_id) VALUES (1, 1, 1, 90, 'X', 102, 102, 1, 1, 1, 1, 1)")
    try:
        g.c.execute(sql)
        refused = False
    except sqlite3.IntegrityError:
        refused = True
    assert refused, "a part with the wrong code joined the order"


def test_wrong_code(tmp_path):
    check_wrong_code(tmp_path)


def test_order_closes_at_quantity(tmp_path):
    g = Rig(tmp_path)
    msg(g.c, "1", "DOWNLOAD", part_code=101, qty=2), msg(g.c, "2", "ACTIVATE")
    g.step()
    g.step(make=1), g.step(make=1, Part_nResult=2), g.step(make=1, Part_nResult=1), g.step(make=1)
    s = msg(g.c, "3", "STATUS")
    assert (s["status"], s["good"], s["scrap"]) == ("CLOSED", 2, 1)
    assert g.rows("SELECT no_order FROM part ORDER BY part_id")[-1] == ("NO_ORDER",)
    assert orders.accepts(g.c, 101) == (False, "NO_ORDER")
    assert msg(g.c, "4", "CLOSE", reason="x")["error"] == "WRONG_STATUS"


def test_partial_close(tmp_path):
    g = Rig(tmp_path)
    msg(g.c, "1", "DOWNLOAD", part_code=101, qty=10), msg(g.c, "2", "ACTIVATE")
    g.step(), g.step(make=1)
    assert msg(g.c, "3", "CLOSE")["error"] == "REASON_NEEDED"
    s = msg(g.c, "4", "CLOSE", reason="material shortage")
    assert (s["status"], s["good"], s["qty"]) == ("CLOSED_SHORT", 1, 10)
    with pytest.raises(sqlite3.IntegrityError, match="closed"):
        g.c.execute("UPDATE work_order SET status = 'ACTIVE', closed_ms = NULL, close_reason = NULL")


@pytest.fixture
def cell(tmp_path):
    g = Rig(tmp_path)
    g.step()
    for i in range(6):
        g.step(make=1, Part_nResult=2 if i == 5 else 1)
    with Server(g.path, tmp_path / "reports", port=0) as srv:
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        k = Client(srv.server_address[1])
        yield g, k, tmp_path / "reports", srv.server_address[1]
        k.close()
        srv.shutdown()


def sn(n):
    return f"FC-001-{n:07d}"


def run(k, n, values, **kw):
    b = k.ask("BEGIN", serial=sn(n), **kw)
    assert b["ok"], b
    for s, v in zip(b["steps"], values):
        r = k.ask("RESULT", run=b["run"], step=s["step"], value=v)
        assert r["ok"], r
        if r["next"] is None:
            break
    return k.ask("FINISH", run=b["run"])


def check_limits(k):
    assert run(k, 1, GOOD)["result"] == "PASS"
    assert run(k, 2, [100.0, 5.0, 4.5])["result"] == "PASS"             # exactly on a limit is a pass
    assert run(k, 3, [500.0, 5.0001, 5.0])["result"] == "FAIL"
    assert run(k, 4, [99.999, 2.0, 5.0])["result"] == "FAIL"


def test_limits(cell):
    check_limits(cell[1])


def test_stop_on_fail_and_run_to_the_end(cell):
    g, k, *_ = cell
    assert run(k, 1, [500.0, 9.0, 5.0])["result"] == "FAIL"
    assert run(k, 2, [500.0, 9.0, 5.0], stop_on_fail=False)["result"] == "FAIL"
    assert g.rows("SELECT run_no, COUNT(*) FROM test_result GROUP BY run_no") == [(1, 2), (2, 3)]
    b = k.ask("BEGIN", serial=sn(3))
    k.ask("RESULT", run=b["run"], step=1, value=1.0)
    assert k.ask("RESULT", run=b["run"], step=2, value=2.0)["error"] == "STOPPED_ON_FAIL"


def test_retest_rules_and_report(cell):
    g, k, folder, _ = cell
    assert run(k, 1, [500.0, 9.0], operator="OP-001")["result"] == "FAIL"
    assert run(k, 1, GOOD, operator="OP-002")["result"] == "PASS"
    assert k.ask("BEGIN", serial=sn(1))["error"] == "ALREADY_PASSED"
    r = json.loads((folder / f"{sn(1)}.json").read_text())
    assert r["final"] == "PASS" and [x["result"] for x in r["runs"]] == ["FAIL", "PASS"]
    assert r["runs"][0]["steps"][1] == {"step": 2, "name": "leak", "value": 9.0, "unit": "Pa/s", "low": None, "high": 5.0,
                                        "passed": 0}
    run(k, 2, [1.0]), run(k, 2, [1.0])
    assert k.ask("BEGIN", serial=sn(2))["error"] == "NO_RETEST_LEFT"
    q = {x[0]: x[1:] for x in g.rows("SELECT serial, good, first_good FROM v_part_quality")}
    assert q[sn(1)] == (1, 0) and q[sn(2)] == (0, 0) and q[sn(3)] == (1, 1)


def test_connection_lost_in_the_middle_is_never_a_pass(cell):
    g, k, _, port = cell
    b = k.ask("BEGIN", serial=sn(1))
    for s, v in enumerate(GOOD, 1):
        k.ask("RESULT", run=b["run"], step=s, value=v)
    k.close()                                   # all steps passed, but FINISH never came
    assert g.rows("SELECT result FROM test_run") == [(None,)]
    k2 = Client(port)
    assert run(k2, 1, GOOD)["result"] == "PASS"
    assert g.rows("SELECT attempt, result, note FROM test_run") == [(1, "ABORTED", "RESTARTED"), (2, "PASS", None)]
    k2.close()


def test_lost_reply_can_be_repeated(cell):
    _, k, *_ = cell
    b = k.ask("BEGIN", serial=sn(1))
    a = k.ask("RESULT", run=b["run"], step=1, value=500.0)
    again = k.ask("RESULT", run=b["run"], step=1, value=500.0)
    assert {**a, "id": 0} == {**again, "id": 0}
    assert k.ask("RESULT", run=b["run"], step=1, value=501.0)["error"] == "STEP_ALREADY_DONE"
    assert k.ask("RESULT", run=b["run"], step=3, value=5.0)["error"] == "WRONG_STEP"
    assert k.ask("FINISH", run=b["run"])["error"] == "INCOMPLETE"
    assert k.ask("ABORT", run=b["run"], reason="cable")["result"] == "ABORTED"


@pytest.mark.parametrize("raw", ["null", "NaN", "Infinity"])
def test_no_value_is_a_fail(cell, raw):
    g, k, *_ = cell
    b = k.ask("BEGIN", serial=sn(1))
    k.sock.sendall(f'{{"id": 9, "cmd": "RESULT", "run": {b["run"]}, "step": 1, "value": {raw}}}\r\n'.encode())
    assert json.loads(k.f.readline())["passed"] is False
    assert k.ask("FINISH", run=b["run"])["result"] == "FAIL"


def test_bad_requests_do_not_stop_the_server(cell):
    _, k, _, port = cell
    for raw, err in [(b"hello", "BAD_MESSAGE"), (b"[1]", "BAD_MESSAGE"), (b'{"id":1,"cmd":"X"}', "UNKNOWN_COMMAND"),
                     (b'{"id":1,"cmd":"BEGIN"}', "MISSING_FIELD"),
                     (b'{"id":1,"cmd":"BEGIN","serial":"../../x"}', "UNKNOWN_SERIAL"),
                     (b'{"id":1,"cmd":"RESULT","run":99,"step":1,"value":true}', "BAD_VALUE"),
                     (b'{"id":1,"cmd":"RESULT","run":99,"step":1,"value":1}', "UNKNOWN_RUN")]:
        k.sock.sendall(raw + b"\n")
        assert json.loads(k.f.readline())["error"] == err, raw
    assert k.ask("BEGIN", serial=sn(6))["error"] == "NOT_TESTABLE"
    assert k.ask("BEGIN", serial=sn(1), operator="Jane")["error"] == "UNKNOWN_OPERATOR"
    s = socket.create_connection(("127.0.0.1", port), timeout=5)
    s.sendall(b"x" * 70000)
    s.close()
    assert k.ask("HELLO")["protocol"] == 1


def test_database_refuses_a_wrong_verdict(cell):
    g, k, *_ = cell
    b = k.ask("BEGIN", serial=sn(1))["run"]
    for sql, why in [(f"INSERT INTO test_result VALUES ({b}, 1, 50, 'MOhm', 100, NULL, 1)", "CHECK"),
                     (f"INSERT INTO test_result VALUES ({b}, 1, NULL, 'MOhm', 100, NULL, 1)", "CHECK"),
                     (f"INSERT INTO test_result VALUES ({b}, 1, 50, 'MOhm', 10, NULL, 1)", "limits differ"),
                     (f"UPDATE test_run SET result = 'PASS', ended_ms = started_ms WHERE run_no = {b}", "every step"),
                     ("INSERT INTO operator VALUES (9, 'Jane Doe')", "CHECK"),
                     ("UPDATE part SET result = 1", "final"), ("DELETE FROM part", "final"),
                     ("INSERT INTO state_history VALUES (1, 1, 6, 0, NULL)", "UNIQUE"),
                     ("UPDATE test_limit SET high = 99 WHERE spec_id = 1", "in use")]:
        with pytest.raises(sqlite3.IntegrityError, match=why):
            g.c.execute(sql)


def test_station_works_without_the_network(tmp_path):
    g = Rig(tmp_path)
    g.step(), g.step(make=1)
    s = Station(g.path, tmp_path / "r")
    b = s.begin(sn(1))
    assert [x["unit"] for x in b["steps"]] == ["MOhm", "Pa/s", "Nm"]
    s.c.close()
