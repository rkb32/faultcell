"""Simulated inspection camera on TCP. The protocol is our own, made in the style of an industrial camera's text
command mode. It is NOT Cognex In-Sight or Keyence and will not talk to their tools.

One line in, one line out, ASCII, ends with CR LF:

  VERSION                 200 OK name=faultcell-camera version=1
  STATUS                  200 OK online=1 busy=0 job=1 last=12
  ONLINE 1 | ONLINE 0     200 OK online=1                          409 BUSY while inspecting
  JOB 2                   200 OK job=2                             412 NOT_OFFLINE, 401 BAD_ARGUMENT
  TRIG                    202 ACCEPTED id=13                       423 OFFLINE, 409 BUSY
  RESULT                  200 OK id=13 pass=1 code=345 x=12.345 y=-3.210 a=45.123 reason=OK
                          409 BUSY id=13, 404 NO_RESULT, 408 TIMEOUT id=13, 500 FAULT id=13
  anything else           400 BAD_COMMAND
  SIM <kind> [seed]       puts the next part under the camera (simulation only, a real camera has no such command)
  SIM DELAY <ms>          makes the camera slow (simulation only)
  SIM NEST <mm> <deg>     parts sit this close to the middle (simulation only)
  SIM AT <x> <y> <deg>    the next parts sit exactly here (simulation only)

Run: python -m vision.server --port 5300 --sim"""
import argparse
import socketserver
import threading
import time

from vision.part import JOBS

MAX_LINE = 128


class SceneSource:
    """Stands in for the lens and the part in front of it."""

    def __init__(self, camera, kind="good", seed=1):
        self.camera, self.kind, self.seed, self.delay, self.truth = camera, kind, seed, 0.0, None
        self.nest, self.at = None, None     # how far off a part can sit (mm, deg), or one exact place (x, y, deg)

    def grab(self, job):
        from vision import scene
        time.sleep(self.delay)
        pose = self.at
        if pose is None and self.nest:
            import numpy as np
            mm, deg = self.nest
            pose = tuple(np.random.default_rng([self.seed, 77]).uniform([-mm, -mm, -deg], [mm, mm, deg]))
        image, self.truth = scene.render(self.camera, self.kind, self.seed, 1, pose=pose)
        self.seed += 1
        return image


class CameraCore:
    """The camera's state, without the network. Safe to call from several connections."""

    def __init__(self, source, inspectors, inspect_timeout=3.0, sim=False):
        self.source, self.inspectors, self.limit, self.sim = source, inspectors, inspect_timeout, sim
        self.lock = threading.RLock()
        self.online, self.job, self.last = False, min(inspectors), 0
        self.working = False            # the worker thread is alive, even after its time is up
        self.started = 0.0
        self.reply = None               # what RESULT answers for `last`

    def handle(self, line):
        words = line.split()
        if not words or len(line) > MAX_LINE or not line.isascii() or not line.isprintable():
            return "400 BAD_COMMAND"
        run = {"VERSION": self._version, "STATUS": self._status, "ONLINE": self._online, "JOB": self._job,
               "TRIG": self._trig, "RESULT": self._result}.get(words[0])
        if words[0] == "SIM" and self.sim:
            run = self._sim
        if run is None:
            return "400 BAD_COMMAND"
        with self.lock:
            if self.working and self.reply is None and time.monotonic() - self.started > self.limit:
                self.reply = f"408 TIMEOUT id={self.last}"
            return run(words[1:])

    def _version(self, a):
        return "401 BAD_ARGUMENT" if a else "200 OK name=faultcell-camera version=1"

    def _status(self, a):
        if a:
            return "401 BAD_ARGUMENT"
        return f"200 OK online={int(self.online)} busy={int(self.working)} job={self.job} last={self.last}"

    def _online(self, a):
        if a not in (["0"], ["1"]):
            return "401 BAD_ARGUMENT"
        if self.working:
            return f"409 BUSY id={self.last}"
        self.online = a == ["1"]
        return f"200 OK online={a[0]}"

    def _job(self, a):
        if len(a) != 1 or not a[0].isdigit() or int(a[0]) not in self.inspectors:
            return "401 BAD_ARGUMENT"
        if self.online:
            return "412 NOT_OFFLINE"
        self.job, self.reply, self.last = int(a[0]), None, self.last
        return f"200 OK job={self.job}"

    def _trig(self, a):
        if a:
            return "401 BAD_ARGUMENT"
        if not self.online:
            return "423 OFFLINE"
        if self.working:
            return f"409 BUSY id={self.last}"
        self.last += 1
        self.working, self.reply, self.started = True, None, time.monotonic()
        threading.Thread(target=self._work, args=(self.last, self.job), daemon=True).start()
        return f"202 ACCEPTED id={self.last}"

    def _work(self, number, job):
        try:
            r = self.inspectors[job].inspect(self.source.grab(job))
            text = (f"200 OK id={number} pass={int(r.passed)} code={r.code} x={r.x:.3f} y={r.y:.3f} a={r.angle:.3f} "
                    f"reason={r.reason}")
        except Exception as e:                      # a camera must answer, not die
            print(f"inspection {number} failed: {e!r}")
            text = f"500 FAULT id={number}"
        with self.lock:
            if time.monotonic() - self.started > self.limit:
                text = f"408 TIMEOUT id={number}"   # too late: never hand out an old result as a fresh one
            self.reply, self.working = text, False

    def _result(self, a):
        if a:
            return "401 BAD_ARGUMENT"
        return self.reply or (f"409 BUSY id={self.last}" if self.working else "404 NO_RESULT")

    def _sim(self, a):
        from vision.scene import KINDS
        try:
            if a[:1] == ["NEST"] and len(a) == 3:      # parts sit in a pallet nest with this much play
                self.source.nest, self.source.at = (float(a[1]), float(a[2])), None
                return "200 OK"
            if a[:1] == ["AT"] and len(a) == 4:        # the next parts sit exactly here
                self.source.at = tuple(map(float, a[1:]))
                return "200 OK"
        except ValueError:
            return "401 BAD_ARGUMENT"
        if len(a) == 2 and a[0] == "DELAY" and a[1].isdigit():
            self.source.delay = int(a[1]) / 1000
        elif a and a[0].lower() in KINDS and (len(a) == 1 or len(a) == 2 and a[1].isdigit()):
            self.source.kind = a[0].lower()
            self.source.seed = int(a[1]) if len(a) == 2 else self.source.seed
        else:
            return "401 BAD_ARGUMENT"
        return "200 OK"


class _Connection(socketserver.BaseRequestHandler):
    def handle(self):
        self.request.settimeout(self.server.idle_timeout)
        data = b""
        try:
            while chunk := self.request.recv(1024):
                data += chunk
                while b"\n" in data:
                    line, data = data.split(b"\n", 1)
                    text = line.rstrip(b"\r").decode("latin-1")
                    self.request.sendall(self.server.core.handle(text).encode("ascii") + b"\r\n")
                if len(data) > 4 * MAX_LINE:        # a sender that never ends its line
                    self.request.sendall(b"400 BAD_COMMAND\r\n")
                    return
        except OSError:                             # idle too long, or the other side is gone
            return


class CameraServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = False
    daemon_threads = True

    def __init__(self, core, host="127.0.0.1", port=0, idle_timeout=60.0):
        super().__init__((host, port), _Connection)
        self.core, self.idle_timeout = core, idle_timeout
        self.port = self.server_address[1]

    def start(self):
        threading.Thread(target=self.serve_forever, kwargs={"poll_interval": .05}, daemon=True).start()
        return self

    def stop(self):
        self.shutdown()
        self.server_close()


def build(camera_seed=101, inspect_timeout=3.0, sim=True):
    """A camera that has calibrated itself on the dot plate."""
    from vision import scene
    from vision.calibrate import calibrate
    from vision.inspector import Inspector
    camera = scene.TrueCamera(camera_seed)
    cal = calibrate(scene.render_target(camera, camera_seed))
    return CameraCore(SceneSource(camera), {j: Inspector(cal, s) for j, s in JOBS.items()}, inspect_timeout, sim), cal


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=5300)
    p.add_argument("--sim", action="store_true", help="allow the SIM commands")
    a = p.parse_args()
    core, cal = build(sim=a.sim)
    print(f"calibrated on {cal.dots} dots, rms {cal.rms_mm:.4f} mm; listening on 127.0.0.1:{a.port}", flush=True)
    CameraServer(core, port=a.port).serve_forever()
