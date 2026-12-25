"""Work order messages. handle() takes one message and returns one reply.

{"message_id": "m1", "type": "DOWNLOAD", "order_no": "WO-1", "part_code": 101, "qty": 400}
{"message_id": "m2", "type": "ACTIVATE", "order_no": "WO-1"}
{"message_id": "m3", "type": "CLOSE", "order_no": "WO-1", "reason": "material shortage"}
{"message_id": "m4", "type": "STATUS", "order_no": "WO-1"}

The same message_id always gets the same reply and never acts twice. To try again after a refusal, send a new id.
An order closes by itself at its quantity of good parts (trigger order_close_at_qty).
"""
import json
import sqlite3

import db


class Refused(Exception):
    pass


def _no(code, text=""):
    return {"ok": False, "error": code, "text": text}


def _order(c, msg):
    row = c.execute("SELECT o.*, v.good, v.scrap FROM work_order o JOIN v_order v ON v.order_no = o.order_no "
                    "WHERE o.order_no = ?", (msg["order_no"],)).fetchone()
    if row is None:
        raise Refused("UNKNOWN_ORDER")
    return row


def _download(c, msg, now):
    code, qty = msg["part_code"], msg["qty"]
    if type(qty) is not int or type(code) is not int or not isinstance(msg["order_no"], str):
        raise Refused("BAD_MESSAGE", "order_no is text, part_code and qty are whole numbers")
    if c.execute("SELECT 1 FROM part_type WHERE code = ?", (code,)).fetchone() is None:
        raise Refused("UNKNOWN_PART_CODE", str(code))
    if c.execute("SELECT 1 FROM work_order WHERE order_no = ?", (msg["order_no"],)).fetchone():
        raise Refused("ORDER_EXISTS")
    c.execute("INSERT INTO work_order (order_no, cell_id, part_code, qty, status, created_ms) "
              "VALUES (?, 1, ?, ?, 'RELEASED', ?)", (msg["order_no"], code, qty, now))


def _activate(c, msg, now):
    if _order(c, msg)["status"] != "RELEASED":
        raise Refused("WRONG_STATUS", _order(c, msg)["status"])
    if c.execute("SELECT 1 FROM work_order WHERE cell_id = 1 AND status = 'ACTIVE'").fetchone():
        raise Refused("OTHER_ORDER_ACTIVE")
    c.execute("UPDATE work_order SET status = 'ACTIVE' WHERE order_no = ?", (msg["order_no"],))


def _close(c, msg, now):
    if _order(c, msg)["status"] not in ("RELEASED", "ACTIVE"):
        raise Refused("WRONG_STATUS", _order(c, msg)["status"])
    if not msg.get("reason"):
        raise Refused("REASON_NEEDED", "the order is short of its quantity")
    c.execute("UPDATE work_order SET status = 'CLOSED_SHORT', closed_ms = ?, close_reason = ? WHERE order_no = ?",
              (now, msg["reason"], msg["order_no"]))


ACTIONS = {"DOWNLOAD": _download, "ACTIVATE": _activate, "CLOSE": _close, "STATUS": lambda c, m, n: None}


def handle(c, msg, now_ms):
    mid = msg.get("message_id")
    if not isinstance(mid, str) or not 1 <= len(mid) <= 64:
        return _no("BAD_MESSAGE", "message_id is missing")
    if msg.get("type") not in ACTIONS:
        return _no("BAD_MESSAGE", "unknown type")
    body = json.dumps(msg, sort_keys=True)
    with db.tx(c, wait_s=5):
        old = c.execute("SELECT body, reply FROM order_message WHERE message_id = ?", (mid,)).fetchone()
        if old:
            return json.loads(old["reply"]) if old["body"] == body else _no("MESSAGE_ID_REUSED")
        c.execute("SAVEPOINT act")
        try:
            ACTIONS[msg["type"]](c, msg, now_ms)
            o = _order(c, msg)
            reply = {"ok": True, "order_no": o["order_no"], "status": o["status"], "part_code": o["part_code"],
                     "qty": o["qty"], "good": o["good"], "scrap": o["scrap"]}
        except Refused as e:
            reply = _no(*e.args)
        except KeyError as e:
            reply = _no("BAD_MESSAGE", f"{e.args[0]} is missing")
        except sqlite3.IntegrityError as e:
            reply = _no("REFUSED_BY_DATABASE", str(e))
        if not reply["ok"]:
            c.execute("ROLLBACK TO act")
        c.execute("RELEASE act")
        c.execute("INSERT INTO order_message VALUES (?, ?, ?, ?)", (mid, now_ms, body, json.dumps(reply)))
        return reply


def accepts(c, code):
    """For the PLC: may a part with this code be processed now? Returns (yes, reason)."""
    o = c.execute("SELECT part_code FROM work_order WHERE cell_id = 1 AND status = 'ACTIVE'").fetchone()
    if o is None:
        return False, "NO_ORDER"
    return (True, "OK") if o["part_code"] == code else (False, "WRONG_CODE")
