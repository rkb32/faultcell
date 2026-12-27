"""MCP server (stdio) for the recovery drill. Standard library only.

Usage: python3 server.py [--so cell.so] [--alarms alarms.json]
Run it where the drill runs (Linux/WSL). The PLC library and alarms file are fixed at start: a client
cannot point the server at other files or run commands. Nothing is written to alarms.json.
"""
import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "drill"))
import drill    # noqa: E402
import suggest  # noqa: E402

PROTOCOLS = ("2025-06-18", "2025-03-26", "2024-11-05")


def schema(required=(), **properties):
    return {"type": "object", "properties": properties, "required": list(required), "additionalProperties": False}


ALARM = {"type": "string", "description": "alarm name, for example GATE (see list_alarms)"}
TOOLS = [
    {"name": "list_alarms", "description": "Alarms, their written recovery steps, allowed steps and other causes.",
     "inputSchema": schema()},
    {"name": "test_steps", "description": "Drill one alarm in the simulation, with its written steps or your list. "
     "Passing means an engineer may review it, not that it is safe on a real machine.",
     "inputSchema": schema(["alarm"], alarm=ALARM, steps={"type": "array", "items": {"type": "string"},
                                                          "description": "default: the written steps"})},
    {"name": "suggest_steps", "description": "Search offline for step lists that pass the drill when the written "
     "ones fail. Can take minutes.",
     "inputSchema": schema(["alarm"], alarm=ALARM, cause={"type": "string", "enum": sorted(drill.CAUSES)},
                           budget={"type": "integer", "minimum": 1, "maximum": 5000})},
]


class BadCall(Exception):
    """The request cannot be done; the message goes back to the client."""


def call(name, arguments, config):
    tool = next((t for t in TOOLS if t["name"] == name), None)
    if tool is None:
        raise BadCall(f"unknown tool {name!r}")
    if not isinstance(arguments, dict) or set(arguments) - set(tool["inputSchema"]["properties"]):
        raise BadCall("unexpected arguments")
    alarms = json.loads(config.alarms.read_text(encoding="utf-8"))  # fresh, so edits are picked up
    names = suggest.fault_names()
    if name == "list_alarms":
        return {"alarms": {names[n]: a for n, a in alarms.items() if n in names},
                "allowed_steps": suggest.vocabulary(alarms),
                "other_causes": {cause: alarm for cause, (alarm, _) in drill.CAUSES.items()}}
    numbers = {fault: number for number, fault in names.items()}
    fault = arguments.get("alarm")
    if not isinstance(fault, str) or fault not in numbers:
        raise BadCall(f"alarm must be one of {', '.join(numbers)}")
    if not config.so.is_file():
        raise BadCall(f"no PLC library at {config.so}; run build.sh")
    number = numbers[fault]
    with suggest.Drills(alarms, config.so) as drills:
        if name == "test_steps":
            current = list(alarms.get(number, {"steps": []})["steps"])
            steps = arguments.get("steps", current)
            why = suggest.rejection(current, steps, suggest.vocabulary(alarms),
                                    fault) if "steps" in arguments else None
            if why:
                return {"passed": False, "not_drilled": why}
            causes = [None] + [c for c, (alarm, _) in drill.CAUSES.items() if alarm == fault]
            verdict = suggest.check(drills, number, fault, steps, causes)
            order = suggest.unsafe_order(steps, fault)
            return {"passed": not verdict[None] and not order, "steps": steps,
                    **({"unsafe_order": order} if order else {}),
                    "causes": {c or fault: "OK" if not r else f"{r['result']}: {r['detail']}"
                               for c, r in verdict.items()},
                    "note": "passed = safe step order and main fault at every start moment; see causes for the others"}
        cause, budget = arguments.get("cause"), arguments.get("budget", 500)
        if cause is not None and (not isinstance(cause, str) or drill.CAUSES.get(cause, ("",))[0] != fault):
            raise BadCall(f"{cause!r} is not a cause of {fault}")
        if type(budget) is not int or not 1 <= budget <= 5000:
            raise BadCall("budget must be 1 to 5000")
        report = suggest.suggest(drills, number, fault, [cause] if cause else [], budget=budget)
        report["failing"] = {c or fault: f"{r['result']}: {r['detail']}" for c, r in report["failing"].items()}
        report["note"] = "suggestions passed the simulation only; an engineer must approve them"
        return report


def handle(message, config):
    """One JSON-RPC message in, the reply out (None for notifications)."""
    if not isinstance(message, dict) or not isinstance(message.get("method"), str):
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "invalid request"}}
    if "id" not in message:
        return None
    reply = {"jsonrpc": "2.0", "id": message["id"]}
    method, params = message["method"], message.get("params") or {}
    if not isinstance(params, dict):
        return {**reply, "error": {"code": -32602, "message": "params must be an object"}}
    if method == "initialize":
        asked = params.get("protocolVersion")
        return {**reply, "result": {"protocolVersion": asked if asked in PROTOCOLS else PROTOCOLS[0],
                                    "capabilities": {"tools": {}},
                                    "serverInfo": {"name": "faultcell-drill", "version": "0.1.0"}}}
    if method == "ping":
        return {**reply, "result": {}}
    if method == "tools/list":
        return {**reply, "result": {"tools": TOOLS}}
    if method == "tools/call":
        try:
            text, failed = json.dumps(call(params.get("name"), params.get("arguments", {}), config)), False
        except BadCall as error:
            text, failed = str(error), True
        except Exception as error:  # the server must outlive a broken alarms file or a crashed drill
            text, failed = f"{type(error).__name__}: {error}", True
        return {**reply, "result": {"content": [{"type": "text", "text": text}], "isError": failed}}
    return {**reply, "error": {"code": -32601, "message": f"unknown method {method}"}}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--so", type=Path, default=drill.TOOLS / "cell.so")
    parser.add_argument("--alarms", type=Path, default=drill.ROOT / "alarms.json")
    config = parser.parse_args()
    # stdout carries the protocol only; anything printed elsewhere (also by the PLC library) goes to stderr
    out = os.fdopen(os.dup(1), "w", encoding="utf-8", newline="\n")
    os.dup2(2, 1)
    for line in sys.stdin.buffer:
        if not line.strip():
            continue
        try:
            reply = handle(json.loads(line.decode("utf-8")), config)
        except ValueError:
            reply = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}
        if reply:
            out.write(json.dumps(reply) + "\n")
            out.flush()


if __name__ == "__main__":
    main()
