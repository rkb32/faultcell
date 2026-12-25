"""End-of-line test station: sequence, limits, retest rules, report per serial, and a TCP/JSON server.

Python stands in for the LabVIEW side. LABVIEW.md describes the messages and how a VI would send them.
A part passes only after FINISH with every step passed. A lost connection leaves an open run, never a pass.
"""
import json
import math
import os
import pathlib
import re
import socket
import socketserver
import sys
import threading

import db

MAX_LINE = 65536


class StationError(Exception):
    pass


class Station:
    def __init__(self, path, reports, now=db.now_ms):
        self.c = db.connect(path, busy_s=5)
        self.reports, self.now = pathlib.Path(reports), now
        self.reports.mkdir(parents=True, exist_ok=True)

    def begin(self, serial, operator=None, stop_on_fail=True):
        c = self.c
        with db.tx(c, wait_s=5):
            p = c.execute("SELECT * FROM part WHERE serial = ?", (serial,)).fetchone()
            if p is None:
                raise StationError("UNKNOWN_SERIAL", str(serial))
            if p["result"] != 1 or p["code"] is None:
                raise StationError("NOT_TESTABLE", "the cell rejected this part")
            spec = c.execute("SELECT * FROM test_spec WHERE code = ? ORDER BY version DESC LIMIT 1",
                             (p["code"],)).fetchone()
            if spec is None:
                raise StationError("NO_SPEC", str(p["code"]))
            op = None
            if operator is not None:
                op = c.execute("SELECT operator_id FROM operator WHERE alias = ?", (operator,)).fetchone()
                if op is None:
                    raise StationError("UNKNOWN_OPERATOR", str(operator))
            # The newest BEGIN wins: a run left open by a crash is closed as aborted, not as failed
            c.execute("UPDATE test_run SET ended_ms = MAX(started_ms, ?), result = 'ABORTED', note = 'RESTARTED' "
                      "WHERE part_id = ? AND result IS NULL", (self.now(), p["part_id"]))
            past = [r["result"] for r in c.execute("SELECT result FROM test_run WHERE part_id = ?", (p["part_id"],))]
            if "PASS" in past:
                raise StationError("ALREADY_PASSED", serial)
            if past.count("FAIL") >= spec["max_fails"]:
                raise StationError("NO_RETEST_LEFT", f"{past.count('FAIL')} failed runs")
            run = c.execute("INSERT INTO test_run (part_id, spec_id, attempt, operator_id, stop_on_fail, started_ms) "
                            "VALUES (?, ?, ?, ?, ?, ?)", (p["part_id"], spec["spec_id"], len(past) + 1,
                                                          op["operator_id"] if op else None, int(bool(stop_on_fail)),
                                                          self.now())).lastrowid
        return {"run": run, "attempt": len(past) + 1, "spec": spec["version"], "steps": self._limits(run)}

    def _limits(self, run):
        return [dict(r) for r in self.c.execute(
            "SELECT l.step_no AS step, l.name, l.unit, l.low, l.high FROM test_limit l JOIN test_run r "
            "ON r.spec_id = l.spec_id WHERE r.run_no = ? ORDER BY l.step_no", (run,))]

    def _open_run(self, run):
        r = self.c.execute("SELECT r.*, p.serial FROM test_run r JOIN part p ON p.part_id = r.part_id "
                           "WHERE run_no = ?", (run,)).fetchone()
        if r is None:
            raise StationError("UNKNOWN_RUN", str(run))
        return r

    def result(self, run, step, value):
        c = self.c
        if isinstance(value, bool) or not (value is None or isinstance(value, (int, float))):
            raise StationError("BAD_VALUE", "value is a number or null")
        value = float(value) if value is not None and math.isfinite(value) else None
        with db.tx(c, wait_s=5):
            r, limits = self._open_run(run), self._limits(run)
            done = c.execute("SELECT * FROM test_result WHERE run_no = ? ORDER BY step_no", (run,)).fetchall()
            old = next((d for d in done if d["step_no"] == step), None)
            if old:         # the reply was lost and the client sends the step again
                if old["value"] != value:
                    raise StationError("STEP_ALREADY_DONE", f"step {step} is stored as {old['value']}")
            else:
                if r["result"] is not None:
                    raise StationError("RUN_CLOSED", r["result"])
                if r["stop_on_fail"] and any(not d["passed"] for d in done):
                    raise StationError("STOPPED_ON_FAIL", "send FINISH")
                want = limits[len(done)]["step"] if len(done) < len(limits) else None
                if step != want:
                    raise StationError("WRONG_STEP", f"expected {want}")
                old = self._store(run, limits[len(done)], value)
                done.append(old)
        stop = r["stop_on_fail"] and not old["passed"]
        nxt = limits[len(done)]["step"] if len(done) < len(limits) and not stop else None
        return {"step": step, "passed": bool(old["passed"]), "next": nxt}

    def _store(self, run, lim, value):
        ok = value is not None and (lim["low"] is None or value >= lim["low"]) \
            and (lim["high"] is None or value <= lim["high"])
        self.c.execute("INSERT INTO test_result VALUES (?, ?, ?, ?, ?, ?, ?)",
                       (run, lim["step"], value, lim["unit"], lim["low"], lim["high"], int(ok)))
        return {"step_no": lim["step"], "value": value, "passed": int(ok)}

    def finish(self, run):
        c = self.c
        with db.tx(c, wait_s=5):
            r = self._open_run(run)
            if r["result"] is None:
                done = [x["passed"] for x in c.execute("SELECT passed FROM test_result WHERE run_no = ?", (run,))]
                if all(done) and len(done) < len(self._limits(run)):
                    raise StationError("INCOMPLETE", "steps are missing: measure them or send ABORT")
                self._end(run, "PASS" if all(done) else "FAIL", None)
        res = self._open_run(run)["result"]
        return {"result": res, "report": self.write_report(r["serial"]).name}

    def abort(self, run, reason):
        with db.tx(self.c, wait_s=5):
            r = self._open_run(run)
            if r["result"] is None:
                self._end(run, "ABORTED", str(reason)[:200])
        return {"result": self._open_run(run)["result"], "report": self.write_report(r["serial"]).name}

    def _end(self, run, result, note):
        self.c.execute("UPDATE test_run SET ended_ms = MAX(started_ms, ?), result = ?, note = ? WHERE run_no = ?",
                       (self.now(), result, note, run))

    def report(self, serial):
        p = self.c.execute("SELECT * FROM part WHERE serial = ?", (serial,)).fetchone()
        if p is None:
            raise StationError("UNKNOWN_SERIAL", str(serial))
        runs = []
        for r in self.c.execute("SELECT r.*, o.alias FROM test_run r LEFT JOIN operator o "
                                "ON o.operator_id = r.operator_id WHERE part_id = ? ORDER BY attempt", (p["part_id"],)):
            steps = [dict(x) for x in self.c.execute(
                "SELECT t.step_no AS step, l.name, t.value, t.unit, t.low, t.high, t.passed FROM test_result t "
                "JOIN test_limit l ON l.step_no = t.step_no AND l.spec_id = ? WHERE t.run_no = ? ORDER BY t.step_no",
                (r["spec_id"], r["run_no"]))]
            runs.append({"attempt": r["attempt"], "operator": r["alias"], "result": r["result"], "note": r["note"],
                         "started_ms": r["started_ms"], "ended_ms": r["ended_ms"], "steps": steps})
        final = [r["result"] for r in runs if r["result"] in ("PASS", "FAIL")]
        return {"serial": serial, "code": p["code"], "final": final[-1] if final else "NOT_TESTED", "runs": runs}

    def write_report(self, serial):
        """The database is the record. The file is a copy and can be written again at any time."""
        if not re.fullmatch(r"FC-\d{3,}-\d{7,}", serial):
            raise StationError("BAD_SERIAL", "")
        path = self.reports / f"{serial}.json"
        tmp = path.with_suffix(f".{os.getpid()}-{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps(self.report(serial), indent=1), encoding="utf-8")
        os.replace(tmp, path)
        return path


# ---------- TCP ----------
def _no_nan(_):
    return None


class _Handler(socketserver.StreamRequestHandler):
    timeout = 300       # drop a client that has been silent for 5 minutes

    def handle(self):
        s = Station(*self.server.station_args)
        try:
            while True:
                line = self.rfile.readline(MAX_LINE + 1)
                if not line or not line.endswith(b"\n"):
                    if len(line) > MAX_LINE:
                        self._send({"id": None, "ok": False, "error": "TOO_LONG", "text": ""})
                    return
                self._send(answer(s, line))
        except (socket.timeout, ConnectionError):
            return
        finally:
            s.c.close()

    def _send(self, reply):
        self.wfile.write(json.dumps(reply).encode() + b"\r\n")      # CRLF suits LabVIEW's TCP Read in CRLF mode


def answer(station, line):
    """One request line in, one reply dict out. Never raises for bad input."""
    mid = None
    try:
        m = json.loads(line, parse_constant=_no_nan)
        mid, cmd = m.get("id"), m.get("cmd")
        if cmd == "HELLO":
            out = {"station": "faultcell test station", "protocol": 1}
        elif cmd == "BEGIN":
            out = station.begin(m["serial"], m.get("operator"), m.get("stop_on_fail", True))
        elif cmd == "RESULT":
            out = station.result(m["run"], m["step"], m["value"])
        elif cmd == "FINISH":
            out = station.finish(m["run"])
        elif cmd == "ABORT":
            out = station.abort(m["run"], m.get("reason", ""))
        elif cmd == "REPORT":
            out = station.report(m["serial"])
        else:
            raise StationError("UNKNOWN_COMMAND", str(cmd))
        return {"id": mid, "ok": True, **out}
    except StationError as e:
        return {"id": mid, "ok": False, "error": e.args[0], "text": e.args[1]}
    except KeyError as e:
        return {"id": mid, "ok": False, "error": "MISSING_FIELD", "text": str(e.args[0])}
    except (ValueError, AttributeError, TypeError) as e:
        return {"id": mid, "ok": False, "error": "BAD_MESSAGE", "text": type(e).__name__}
    except Exception as e:      # for example a full disk: tell the client, keep the server alive
        return {"id": mid, "ok": False, "error": "SERVER_ERROR", "text": type(e).__name__}


class Server(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = os.name != "nt"       # on Windows this option would let two servers share the port

    def __init__(self, path, reports, host="127.0.0.1", port=5025, now=db.now_ms):
        self.station_args = (path, reports, now)
        super().__init__((host, port), _Handler)


class Client:
    """Stand-in for the VI."""
    def __init__(self, port, host="127.0.0.1"):
        self.sock = socket.create_connection((host, port), timeout=5)
        self.f, self.n = self.sock.makefile("rb"), 0

    def ask(self, cmd, **fields):
        self.n += 1
        self.sock.sendall(json.dumps({"id": self.n, "cmd": cmd, **fields}).encode() + b"\r\n")
        r = json.loads(self.f.readline())
        assert r["id"] == self.n, "reply belongs to another request"
        return r

    def close(self):
        self.f.close()
        self.sock.close()


if __name__ == "__main__":
    with Server(sys.argv[1], sys.argv[2]) as srv:
        print("listening on", srv.server_address)
        srv.serve_forever()
