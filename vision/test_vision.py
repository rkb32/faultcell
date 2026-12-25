"""python -m pytest -q vision    (from the faultcell folder)"""
import dataclasses
import socket
import threading
import time
from pathlib import Path

import numpy as np
import pytest

from vision import acceptance as A
from vision import inspector as I
from vision import scene
from vision.calibrate import Calibration, CalibrationError, calibrate
from vision.client import NError, VisionClient, VisionFields
from vision.inspector import Inspector, Result
from vision.part import JOBS, decode, encode
from vision.server import CameraCore, CameraServer, SceneSource


# --- pictures, code and calibration
def test_same_seed_same_picture():
    cam = scene.TrueCamera(101)
    a, b, c = (scene.render(cam, "scratch", s)[0] for s in (5, 5, 6))
    assert (a == b).all() and (a != c).any()


def test_code_detects_every_single_and_double_error():
    assert all(decode(encode(c)) == c for c in range(1, 1024))
    assert decode(np.ones((5, 5))) == decode(np.zeros((5, 5))) == 0
    for c in (1, 345, 1023):
        for i in range(25):
            for j in range(i, 25):
                d = encode(c).ravel()
                d[[i, j]] ^= True
                assert decode(d) == 0


@pytest.mark.parametrize("seed", [11, 12, 13, 14])
def test_calibration_finds_the_true_camera(seed):
    assert A.calibration_error(seed) < A.L.CALIBRATION_MAX_MM


def test_calibration_refuses_bad_plates(tmp_path):
    img = scene.render_target(scene.TrueCamera(101), 1)
    half = img.copy()
    half[:, :400] = 200
    for bad in (half, np.full_like(img, 200), scene.render(scene.TrueCamera(101), "good", 1)[0]):
        with pytest.raises(CalibrationError):
            calibrate(bad)
    cal = calibrate(img)
    cal.save(tmp_path / "c.json")
    assert Calibration.load(tmp_path / "c.json").px_to_mm(100., 200.) == pytest.approx(cal.px_to_mm(100., 200.))


def test_inspector_never_sees_the_truth():
    for f in ("inspector.py", "calibrate.py"):
        assert "scene" not in Path(A.__file__).with_name(f).read_text().replace("scenes", "")


def test_part_hanging_out_of_the_picture_is_rejected():
    cam, _, ins = A.station(101)
    assert not ins.inspect(scene.render(cam, "good", 3, pose=(66, 0, 20))[0]).passed


def test_right_part_wrong_job():
    cam, cal, _ = A.station(101)
    img, _ = scene.render(cam, "good", 3)
    assert Inspector(cal, JOBS[1]).inspect(img).passed
    assert Inspector(cal, JOBS[2]).inspect(img).reason == "HOLE_SIZE"


def test_covered_part_is_not_only_caught_as_a_scratch(monkeypatch):
    """Found on tuning seeds: an object over the notch was once rejected only because it looked like a scratch."""
    cam, _, ins = A.station(101)
    monkeypatch.setattr(ins, "_scratch", lambda flat, metal: (0.0, 0.0))
    for s in range(15):
        img, t = scene.render(cam, "occluded", 1_100_000 + s)
        assert ins.inspect(img).reason == "OCCLUDED", t.detail


# --- the acceptance test itself: it must accept the real inspector and refuse broken ones
@pytest.fixture(scope="module")
def lot():
    kinds = ["good"] * 12 + A.BAD * 2 + ["empty"]
    pairs = [A.one((101, k, 2_000_000 + i, {})) for i, k in enumerate(kinds)]
    repeats = [A.one((101, "good", 2_000_000, {"shot": s + 1})) for s in range(5)]
    return pairs, repeats, A.calibration_error(101)


def test_real_inspector_is_accepted(lot):
    m, ok = A.judge(*lot)
    assert all(ok.values()), (m, ok)


BROKEN = {"always passes": (lambda r: dataclasses.replace(r, passed=True, reason="OK"), "false accepts"),
          "always rejects": (lambda r: dataclasses.replace(r, passed=False, reason="SCRATCH"), "false rejects"),
          "x and y swapped": (lambda r: dataclasses.replace(r, x=r.y, y=r.x), "position"),
          "0.4 mm off": (lambda r: dataclasses.replace(r, x=r.x + .4), "position"),
          "turned half round": (lambda r: dataclasses.replace(r, angle=r.angle + 180), "angle"),
          "wrong code": (lambda r: dataclasses.replace(r, code=r.code ^ 1 if r.code else 0), "wrong codes")}


@pytest.mark.parametrize("name", BROKEN)
def test_broken_inspector_is_refused(lot, name):
    change, check = BROKEN[name]
    pairs, repeats, cal = lot
    _, ok = A.judge([(change(r), t) for r, t in pairs], [(change(r), t) for r, t in repeats], cal)
    assert not ok[check]


def test_no_evidence_is_a_fail(lot):
    good_only = [p for p in lot[0] if p[1].good]
    assert not A.judge(good_only)[1]["false accepts"] and not A.judge([])[1]["position"]


# --- a picture that cannot be judged must not pass
SCRATCHED = [(303, "scratch", 5_000_000 + i, {"noise": v}) for v in (30, 40) for i in range(16, 64)
             if (["good"] * 16 + A.BAD * 3)[i % 37] == "scratch"]


def test_bad_pictures_are_refused(monkeypatch):
    jobs = SCRATCHED + [(101, "good", 1_000_000 + i, {"blur": 3}) for i in range(5)]
    for r, _ in map(A.one, jobs):
        assert r.reason == "BAD_PICTURE" and not r.passed and r.code == 0


def test_without_the_check_a_scratched_part_slips_through(monkeypatch):
    monkeypatch.setattr(I, "MAX_NOISE", float("inf"))
    assert any(A.one(j)[0].passed for j in SCRATCHED)


def test_worst_normal_picture_is_not_refused():
    for i in range(8):
        assert A.one((101, "good", 1_000_000 + i, {"noise": 6, "blur": 1.5}))[0].reason == "OK"


# --- protocol and PLC handshake
class FakeInspector:
    result = Result(True, True, 345, 12.5, -3.25, 45.0, "OK")

    def inspect(self, image):
        if image == "crash":
            raise RuntimeError("lens cap on")
        return self.result


class FakeSource:
    def __init__(self):
        self.gate, self.image = threading.Event(), "ok"
        self.gate.set()

    def grab(self, job):
        self.gate.wait(5)
        return self.image


@pytest.fixture
def rig():
    src = FakeSource()
    core = CameraCore(src, {1: FakeInspector(), 2: FakeInspector()}, inspect_timeout=.3)
    srv = CameraServer(core, idle_timeout=1.0).start()
    cl = VisionClient(port=srv.port, result_timeout=2, socket_timeout=.5)
    yield core, src, srv, cl
    src.gate.set()
    cl.close()
    srv.stop()


def until(cl, trigger, cond, limit=3):
    end = time.monotonic() + limit
    while time.monotonic() < end:
        f = cl.poll(trigger)
        assert not f.xPass or (f.xDone and f.nError == 0)
        assert f.xDone or (f.nCode, f.rX, f.rY, f.rAngle) == (0, 0, 0, 0)
        if cond(f):
            return f
        time.sleep(.01)
    raise AssertionError(f"never happened, last {f}")


def test_plc_field_names():
    assert [f.name for f in dataclasses.fields(VisionFields)] == ["xReady", "xBusy", "xDone", "xPass", "nCode", "rX", "rY",
                                                                 "rAngle", "nError"]


def test_handshake(rig):
    core, src, _, cl = rig
    assert not cl.poll(False).xReady and cl.fields.nError == 0      # offline is not ready, but not a fault either
    core.handle("ONLINE 1")
    assert cl.poll(False).xReady
    src.gate.clear()
    f = cl.poll(True)
    assert f.xBusy and not f.xReady and not f.xDone
    src.gate.set()
    f = until(cl, True, lambda f: f.xDone)
    assert f == VisionFields(False, False, True, True, 345, 12.5, -3.25, 45.0, 0)
    assert cl.poll(True).xDone and core.last == 1                   # trigger held on does not start a second one
    assert cl.poll(False) == VisionFields(xReady=True)              # data is wiped


def test_offline_timeout_crash_and_recovery(rig):
    core, src, _, cl = rig
    assert cl.poll(True).nError == NError.OFFLINE
    core.handle("ONLINE 1")
    cl.poll(False)
    src.gate.clear()
    cl.poll(True)
    assert until(cl, True, lambda f: f.nError).nError == NError.TIMEOUT
    cl.poll(False)
    assert cl.poll(True).nError == NError.BUSY                      # the stuck exposure is still running
    src.gate.set()
    until(cl, False, lambda f: f.xReady)
    assert core.handle("RESULT") == "408 TIMEOUT id=1"              # its late result is never given out
    src.image = "crash"
    cl.poll(True)
    assert until(cl, True, lambda f: f.nError).nError == NError.FAULT
    src.image = "ok"
    until(cl, False, lambda f: f.xReady)
    assert cl.inspect().xPass


def test_commands_and_refusals(rig):
    core, src, _, _ = rig
    h = core.handle
    assert h("RESULT") == "404 NO_RESULT" and h("TRIG") == "423 OFFLINE"
    assert h("JOB 2") == "200 OK job=2" and h("JOB 9") == h("JOB") == h("JOB x") == "401 BAD_ARGUMENT"
    assert h("ONLINE 1") == "200 OK online=1" and h("JOB 1") == "412 NOT_OFFLINE" and h("ONLINE 2") == "401 BAD_ARGUMENT"
    for bad in ("", "   ", "trig", "FOO", "TRIG\x00", "TR\u00ccG", "V" * 500, "SIM GOOD"):
        assert h(bad) == "400 BAD_COMMAND"
    assert h("TRIG 1") == "401 BAD_ARGUMENT" and core.last == 0
    src.gate.clear()
    assert h("TRIG") == "202 ACCEPTED id=1" and h("TRIG") == h("RESULT") == h("ONLINE 0") == "409 BUSY id=1"


def test_raw_socket_abuse(rig):
    core, _, srv, cl = rig
    core.handle("ONLINE 1")
    with socket.create_connection(("127.0.0.1", srv.port), 2) as s:
        s.sendall(b"STA")
        time.sleep(.05)
        s.sendall(b"TUS\r\nVERSION\n\xff\xfe\r\n")                  # split, joined and binary lines
        got = b""
        while got.count(b"\n") < 3:
            got += s.recv(1024)
        assert [x[:3] for x in got.split(b"\r\n")[:3]] == [b"200", b"200", b"400"]
        s.sendall(b"A" * 5000)                                      # a line that never ends
        assert s.recv(1024).startswith(b"400")
        assert s.recv(1024) == b""
    assert cl.inspect().xPass                                       # and the camera still works
    time.sleep(1.2)                                                 # idle connection was dropped by the camera
    assert cl.poll(False).nError == NError.COMMS and cl.poll(False).xReady


def test_camera_gone_and_back(rig):
    core, _, srv, cl = rig
    core.handle("ONLINE 1")
    assert cl.poll(False).xReady
    srv.stop()
    cl.close()
    assert cl.poll(True).nError == NError.COMMS and not cl.fields.xPass
    again = CameraServer(core, port=0).start()
    cl.addr = ("127.0.0.1", again.port)
    until(cl, False, lambda f: f.xReady)
    again.stop()


@pytest.mark.parametrize("answer", ["hello", "200 OK id=1", "200 OK id=7 pass=1 code=5 x=1 y=1 a=1 reason=OK",
                                    "200 OK id=1 pass=1 code=0 x=1 y=1 a=1 reason=OK",
                                    "200 OK id=1 pass=1 code=5 x=nan y=1 a=1 reason=OK",
                                    "200 OK id=1 pass=2 code=5 x=1 y=1 a=1 reason=OK"])
def test_client_refuses_nonsense(rig, answer):
    core, _, _, cl = rig
    core.handle("ONLINE 1")
    cl.poll(True)
    core._result = lambda a: answer
    f = until(cl, True, lambda f: f.nError)
    assert f.nError == NError.PROTOCOL and not f.xPass


def test_real_pictures_through_the_network():
    cam, cal, ins = A.station(101)
    core = CameraCore(SceneSource(cam), {1: ins}, sim=True)
    srv = CameraServer(core).start()
    cl = VisionClient(port=srv.port, result_timeout=8, socket_timeout=2)
    try:
        core.handle("ONLINE 1")
        for kind, reason in (("good", "OK"), ("scratch", "SCRATCH"), ("empty", "NO_PART")):
            assert core.handle(f"SIM {kind.upper()} 42") == "200 OK"
            f = cl.inspect()
            t = core.source.truth
            assert f.xDone and f.nError == 0 and f.xPass == t.good and cl.reason == reason
            if t.good:
                assert (f.nCode, f.rX, f.rY) == (t.code, pytest.approx(t.x, abs=.25), pytest.approx(t.y, abs=.25))
    finally:
        cl.close()
        srv.stop()
