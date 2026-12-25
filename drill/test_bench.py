"""The blind-test page drives the same machine the drill does. Run in Linux/WSL: python3 -m pytest -q test_bench.py"""
import threading
import urllib.parse
import urllib.request

import pytest

from bench import THINGS, Bench, serve
from drill import ROOT, START_UP, Operator
from plc import LocalPlc
from test_drill import build
from test_robot import fresh


@pytest.fixture(scope="module")
def so(tmp_path_factory):
    return str(build(ROOT / "plc", tmp_path_factory.mktemp("bench") / "cell.so"))


def clear_a_jam(so, look_first=True):
    plc = LocalPlc(so, ROOT / "plc/types.st")
    op = Operator(plc)
    for step in START_UP:
        op.do(step)
    bench = Bench(plc, "/tmp/bench_test.jsonl")
    bench.order = ["FOLLOWING"]
    bench.break_next()
    plc.run(8.0)
    early = bench.act("Pallet track", "Pull out whatever is there")     # gate still shut
    bench.act("Gate", "Pull it open")
    bench.act("Gate", "Padlock on the hasp")
    bench.act("Pallet track", "Pull out whatever is there")
    bench.act("Gate", "Padlock off")
    if look_first:
        bench.act("Inside the fence", "Walk round and look")
    bench.act("Gate", "Push it shut")
    plc.run(0.2)
    bench.act("Panel door", "Press the blue button")
    for step in ("HMI_CLEAR", "HMI_HOME", "HMI_ROBOT_RESET", "HMI_ROBOT_HOME", "HMI_RESET", "HMI_START"):
        op.do(step)     # what the tester presses on the screens
    plc.run(1.0)
    return early, bench.status()


def skip_the_look(so):
    return clear_a_jam(so, look_first=False)


def test_a_jam_can_be_cleared_by_hand(so):
    early, status = fresh(clear_a_jam, so)
    assert "gate is shut" in early
    assert status["running"] and not status["exposed"] and not status["unsafe_motion"], status


def test_not_looking_is_recorded(so):
    _, status = fresh(skip_the_look, so)
    assert status["exposed"], status


def test_the_page_offers_every_action_and_refuses_others(so):
    bench = Bench(None, "/tmp/bench_page.jsonl")
    server = serve(bench, 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}"
    text = urllib.request.urlopen(url).read().decode()
    assert all(action in text for _, _, actions in THINGS.values() for action in actions)
    data = urllib.parse.urlencode({"thing": "Gate", "label": "Blow it up"}).encode()
    assert "Nothing there." in urllib.request.urlopen(url + "/act", data).read().decode()
    server.shutdown()
