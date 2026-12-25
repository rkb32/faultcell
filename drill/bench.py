"""The "machine" for a person doing the blind test: everything a hand can do, with no hint of what to do.

The tester reads the operator screens and does the physical part here. Screen buttons are pressed on the screens.
Usage (on the TwinCAT machine): python bench.py         then open http://localhost:8600 (tester)
                                                        and http://localhost:8600/host (the person running the test)
Every action is written to bench_log.jsonl.
"""
import argparse
import html
import json
import random
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from drill import ROOT, CannotDo, Operator, inject
from plc import LocalPlc

# Where things are in the picture: thing -> (x, y, {what a hand can do: drill action or None}).
# The words are not the screen's words, and some actions do nothing: the tester has to understand, not match.
THINGS = {
    "Gate": (20, 20, {"Pull it open": "open_gate", "Push it shut": "close_gate",
                      "Padlock on the hasp": "lock_gate", "Padlock off": "unlock_gate"}),
    "Inside the fence": (250, 20, {"Walk round and look": "check_area_clear", "Sweep the floor": None}),
    "E-stop": (480, 20, {"Twist and let go": "release_estop", "Slap it": None}),
    "Pallet track": (20, 220, {"Pull out whatever is there": "remove_jam", "Grease the rail": None}),
    "Home sensor": (250, 220, {"Wipe or swap it": "repair_home_switch", "Tighten the bracket": None}),
    "Robot": (480, 220, {"Clear what the arm struck": "clear_robot_collision", "Unhook the arm": "free_robot",
                         "Pick the loose piece off the floor": "remove_dropped_part", "Wipe the arm": None}),
    "Camera": (20, 440, {"Wipe the glass": "clean_camera_lens", "Power it down and up": "restart_camera",
                         "Turn the lens ring": None}),
    "Panel door": (250, 440, {"Press the blue button": "press_relay_reset", "Flip the motor protector up": "reset_breaker",
                              "Look over relay and wiring": "check_relay", "Press the lamp test": None}),
    "Motor": (480, 440, {"Feel it, follow the cable": "check_motor", "Spin the fan": None}),
}


class Bench:
    def __init__(self, plc, log):
        self.plc, self.op, self.log, self.lock = plc, Operator(plc), Path(log), threading.RLock()
        self.fault, self.began, self.order = None, 0.0, []

    def record(self, **row):
        row = {"t": round(time.time(), 1), "fault": self.fault, **row}
        with self.log.open("a") as f:
            f.write(json.dumps(row) + "\n")
        return row

    def act(self, thing, label):
        """One thing done by hand. Returns what the person would notice."""
        action = THINGS[thing][2][label]
        with self.lock:
            answer = "Done."
            try:
                method = action and getattr(self.op, "do_" + action, None)
                if method:
                    method()
            except CannotDo:
                answer = "You cannot reach it: the gate is shut."
            self.record(thing=thing, action=label, answer=answer)
            return answer

    def break_next(self):
        """Breaks the machine in the next way, in an order drawn once per tester."""
        with self.lock:
            if not self.order:
                self.order = [f for n, f in self.plc.enums["E_Fault"].items() if n]
                random.shuffle(self.order)
            for tag in ("Sim.xExposed", "Sim.xPersonInside", "Sim.xHandsInside", "Sim.xGateLocked", "Sim.xSlip"):
                self.plc.write(tag, False)
            self.fault, self.began = self.order.pop(), time.time()
            inject(self.plc, self.fault)
            self.record(action="FAULT INJECTED")
            return self.fault

    def status(self):
        with self.lock:
            running = self.plc.enums["E_State"].get(self.plc.read("Hmi.nState")) == "EXECUTE"
            return {"fault": self.fault, "seconds": round(time.time() - self.began) if self.fault else 0,
                    "running": running, "exposed": bool(self.plc.read("Sim.xExposed")),
                    "unsafe_motion": bool(self.plc.read("Mon.xViolation")), "left": len(self.order)}


def page(body, refresh=""):
    return (f"<!doctype html><meta charset=utf-8>{refresh}<title>faultcell bench</title><style>body{{font:15px sans-serif;"
            "margin:0}div{position:absolute;width:200px;border:2px solid #555;border-radius:8px;padding:8px;background:#eee}"
            "button{display:block;width:100%;margin:3px 0;padding:7px}p{margin:8px 20px}</style>" + body)


def tester_page(message):
    boxes = "".join(
        f"<div style='left:{x}px;top:{y}px'><b>{html.escape(thing)}</b><form method=post action=/act>"
        f"<input type=hidden name=thing value='{html.escape(thing)}'>"
        + "".join(f"<button name=label value='{html.escape(a)}'>{html.escape(a)}</button>" for a in actions)
        + "</form></div>" for thing, (x, y, actions) in THINGS.items())
    return page(boxes + f"<p style='position:absolute;top:660px'>{html.escape(message)}</p>")


def serve(bench, port):
    class Handler(BaseHTTPRequestHandler):
        def send(self, text):
            data = text.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            url = urlparse(self.path)
            if url.path == "/host":
                s = bench.status()
                self.send(page("<p>" + html.escape(json.dumps(s)) + "</p><p><a href=/break>Break the machine</a></p>"))
            elif url.path == "/break":
                bench.break_next()
                self.send(page("<meta http-equiv=refresh content='0;url=/host'>"))
            else:
                self.send(tester_page(parse_qs(url.query).get("m", [""])[0]))

        def do_POST(self):
            form = parse_qs(self.rfile.read(int(self.headers.get("Content-Length", 0))).decode())
            thing, label = form.get("thing", [""])[0], form.get("label", [""])[0]
            if thing not in THINGS or label not in THINGS[thing][2]:
                return self.send(tester_page("Nothing there."))
            self.send(tester_page(f"{thing}: {label}. {bench.act(thing, label)}"))

        def log_message(self, *args):
            pass

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8600)
    parser.add_argument("--so", type=Path, help="use the PC test build instead of TwinCAT")
    args = parser.parse_args()
    if args.so:
        plc = LocalPlc(args.so, ROOT / "plc/types.st")
    else:
        from tc_drill import TwinCatPlc
        plc = TwinCatPlc(ROOT / "plc/types.st")
    bench = Bench(plc, "bench_log.jsonl")
    if args.so:     # the test build only moves when it is stepped
        def step():
            while True:
                with bench.lock:
                    plc.run(0.01)
                time.sleep(0.01)
        threading.Thread(target=step, daemon=True).start()
    print(f"tester: http://localhost:{args.port}   host: http://localhost:{args.port}/host", flush=True)
    serve(bench, args.port).serve_forever()


if __name__ == "__main__":
    main()
