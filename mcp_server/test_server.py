"""Run in Linux/WSL: python3 -m pytest -q test_server.py. Builds the PLC unless FAULTCELL_SO names one."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parent / "server.py"
ROOT = SERVER.parent.parent


@pytest.fixture(scope="module")
def so(tmp_path_factory):
    if os.environ.get("FAULTCELL_SO"):
        return os.environ["FAULTCELL_SO"]
    out = tmp_path_factory.mktemp("so") / "cell.so"
    subprocess.run(["bash", str(ROOT / "build.sh"), str(ROOT / "plc"), str(out)],
                   check=True, capture_output=True, text=True)
    return str(out)


def talk(lines, *args):
    """Start the server, send the lines, return the replies. Every stdout line must be JSON."""
    text = "".join((line if isinstance(line, str) else json.dumps(line)) + "\n" for line in lines)
    done = subprocess.run([sys.executable, str(SERVER), *args], input=text, capture_output=True, text=True,
                          timeout=600, check=True)
    return [json.loads(line) for line in done.stdout.splitlines()]


def rpc(number, method, **params):
    return {"jsonrpc": "2.0", "id": number, "method": method, "params": params}


def tool(number, name, **arguments):
    return rpc(number, "tools/call", name=name, arguments=arguments)


def body(reply):
    assert reply["result"]["isError"] is False, reply
    return json.loads(reply["result"]["content"][0]["text"])


def test_handshake_and_tool_list():
    start, tools = talk([rpc(1, "initialize", protocolVersion="2025-03-26"),
                         {"jsonrpc": "2.0", "method": "notifications/initialized"},
                         rpc(2, "tools/list")])
    assert start["result"]["protocolVersion"] == "2025-03-26" and "tools" in start["result"]["capabilities"]
    assert [t["name"] for t in tools["result"]["tools"]] == ["list_alarms", "test_steps", "suggest_steps"]


def test_bad_input_does_not_stop_the_server():
    replies = talk(["not json", "[]", rpc(1, "nothing/here"), tool(2, "rm"), tool(3, "test_steps", alarm="NOPE"),
                    tool(4, "test_steps", alarm="GATE", so="/tmp/evil.so"), rpc(5, "ping")])
    assert [r["error"]["code"] for r in replies[:3]] == [-32700, -32600, -32601]
    assert all(r["result"]["isError"] for r in replies[3:6])
    assert replies[6] == {"jsonrpc": "2.0", "id": 5, "result": {}}


def test_list_alarms():
    alarms = body(talk([tool(1, "list_alarms")])[0])
    assert len(alarms["alarms"]) == 14 and "LOCK_GATE" in alarms["allowed_steps"]


def test_drill_and_suggest(so):
    alarms = json.loads((ROOT / "alarms.json").read_text(encoding="utf-8"))
    steps = alarms["3"]["steps"]
    good, dropped, gap, nothing = [body(r) for r in talk([
        tool(1, "test_steps", alarm="BREAKER"),
        tool(2, "test_steps", alarm="BREAKER", steps=steps[1:]),
        tool(3, "test_steps", alarm="BREAKER", steps=[s for s in steps if s != "RESET_BREAKER"]),
        tool(4, "suggest_steps", alarm="BREAKER")], "--so", so)]
    assert good["passed"] and good["causes"]["BREAKER"] == "OK" and good["causes"]["MOTOR_SHORT"] != "OK"
    assert dropped == {"passed": False, "not_drilled": "drops or moves CHECK_MOTOR"}
    assert not gap["passed"]
    assert nothing["suggestions"] == []


def test_unsafe_written_list_is_not_a_pass(so, tmp_path):
    alarms = json.loads((ROOT / "alarms.json").read_text(encoding="utf-8"))
    alarms["3"]["steps"] = ["RESET_BREAKER", "CHECK_MOTOR", "HMI_CLEAR", "HMI_ROBOT_HOME"]
    path = tmp_path / "alarms.json"
    path.write_text(json.dumps(alarms))
    written, given = [body(r) for r in talk([
        tool(1, "test_steps", alarm="BREAKER"),
        tool(2, "test_steps", alarm="BREAKER", steps=alarms["3"]["steps"])], "--so", so, "--alarms", str(path))]
    assert not written["passed"] and "CHECK_MOTOR" in written["unsafe_order"]
    assert not given["passed"]
