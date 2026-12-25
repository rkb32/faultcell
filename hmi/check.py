"""Checks the generated Ignition files against the PLC source, SPEC.md and alarms.json. Prints every problem.

Usage: python hmi/check.py
"""
import json
import re
from pathlib import Path

import build

HERE = Path(__file__).resolve().parent
TAG = re.compile(re.escape(build.PROVIDER + build.FOLDER + "/") + r"(\w+/\w+)")
SPEC_NAMES = {"clear": "xCmdClear", "home": "xCmdHome", "reset": "xCmdReset", "start": "xCmdStart", "stop": "xCmdStop",
              "robotreset": "xCmdRobotReset", "robotfaultreset": "xCmdRobotReset", "robothome": "xCmdRobotHome"}


def load():
    project = HERE / "project"
    base = project / "com.inductiveautomation.perspective"
    return {
        "tags": json.loads((HERE / "tags.json").read_text(encoding="utf-8")),
        "views": {p.parent.name: json.loads(p.read_text(encoding="utf-8")) for p in (base / "views").glob("*/view.json")},
        "pages": json.loads((base / "page-config" / "config.json").read_text(encoding="utf-8"))["pages"],
        "library": (project / "ignition" / "script-python" / "faultcell" / "code.py").read_text(encoding="utf-8"),
        "types": (build.ROOT / "plc" / "types.st").read_text(encoding="utf-8"),
        "control": (build.ROOT / "plc" / "control.st").read_text(encoding="utf-8"),
        "spec": (build.ROOT / "SPEC.md").read_text(encoding="utf-8"),
        "alarms": json.loads((build.ROOT / "alarms.json").read_text(encoding="utf-8")),
        "files": project,
    }


def flat(tree):
    return {f"{folder['name']}/{t['name']}": t for folder in tree["tags"] for t in folder["tags"]}


def components(view):
    todo = [view["root"]]
    while todo:
        item = todo.pop()
        todo += item.get("children", [])
        yield item


def expressions(item):
    for prop, config in item.get("propConfig", {}).items():
        binding = config.get("binding", {})
        yield prop, binding.get("config", {}).get("expression") or binding.get("config", {}).get("tagPath", "")


def scripts(item):
    for group, events in item.get("events", {}).items():
        for name, event in events.items():
            yield f"{group}.{name}", event["config"]["script"].strip()


def evaluate(expression, values):
    """Works out an Ignition expression for given tag values. Covers only the functions these screens use."""
    text = TAG.sub(lambda m: f'tag("{m[1]}")', expression).replace('{tag(', '(tag(').replace(')}', '))')
    for old, new in ((r"&&", " and "), (r"\|\|", " or "), (r"!(?!=)", " not "), (r"(?<![<>!=])=(?!=)", "==")):
        text = re.sub(old, new, text)
    return eval(text.strip(), {"tag": lambda n: values[n], "isGood": lambda v: v is not None})


def states_in_spec(spec, enums):
    found = {}
    table = re.search(r"\| Command \| Accepted in \|.*?\n((?:\|.*\n)+)", spec)
    for row in table[1].splitlines()[1:] if table else []:
        name, accepted = (c.strip() for c in row.strip("|").split("|")[:2])
        found[re.sub(r"[^a-z]", "", name.lower())] = {s for s in enums["E_State"] if re.search(rf"\b{s}\b", accepted)}
    return found


def states_in_plc(control, field):
    text = re.sub(r"\(\*.*?\*\)", "", control, flags=re.S)
    stop = re.search(rf"IF Hmi\.{field} AND \((.*?)\) THEN", text)
    if stop:
        return set(re.findall(r"eState = E_State\.(\w+)", stop[1]))
    block = re.search(rf"^IF Hmi\.{field} THEN(.*?)^END_IF", text, re.S | re.M)
    return set(re.findall(r"eState <> E_State\.(\w+)", block[1])) if block else set()


def check(d):
    bad = []
    enums, structs, _ = build.read_plc(d["types"])
    tags = flat(d["tags"])

    # 1. every PLC field has a tag, with the right type, and points at the right variable
    for struct, fields in structs.items():
        for field, type_ in fields.items():
            tag = tags.get(f"{struct}/{field}")
            if not tag:
                bad.append(f"no tag for {struct}.{field}")
            elif tag["dataType"] != build.TYPES[type_] or not tag["opcItemPath"].endswith(f"{struct}.{field}"):
                bad.append(f"tag {struct}/{field} has the wrong type or address")

    # 2. only command bits can be written
    commands = {f"Hmi/{f}" for f in structs["Hmi"] if f.startswith(("xCmd", "xJog")) or f == "nJogBeat"}
    for name, tag in tags.items():
        if tag["valueSource"] == "opc" and tag.get("readOnly", False) == (name in commands):
            bad.append(f"{name} must be {'writable' if name in commands else 'read only'}")

    # 3. one alarm per fault, with the steps of alarms.json
    alarms = tags["Hmi/nFirstOut"].get("alarms", [])
    faults = {n: i for n, i in enums["E_Fault"].items() if i}
    for name, number in faults.items():
        mine = [a for a in alarms if a["setpointA"] == number]
        if len(mine) != 1:
            bad.append(f"fault {name} has {len(mine)} alarms")
            continue
        want = d["alarms"].get(str(number))
        if not want or mine[0]["recoverySteps"].split(",") != want["steps"] or mine[0]["name"] != want["name"]:
            bad.append(f"alarm for {name} does not match alarms.json")
        if mine[0]["mode"] != "Equality" or mine[0]["priority"] not in build.COLOR:
            bad.append(f"alarm for {name} has a wrong mode or priority")
    if {a["setpointA"] for a in alarms} - set(faults.values()):
        bad.append("an alarm exists for an unknown fault")
    if not any(a["priority"] == "Critical" for a in tags["Mon/xViolation"].get("alarms", [])):
        bad.append("unexpected motion has no critical alarm")

    # recovery time: one low alarm per fault on the tag that holds the fault until the machine runs again
    recovery = tags["Recovery/nFault"].get("alarms", [])
    if (sorted(a["setpointA"] for a in recovery) != sorted(faults.values())
            or any(a["priority"] != "Low" or a["mode"] != "Equality" or ":" in a["name"] for a in recovery)
            or len({a["name"] for a in recovery}) != len(recovery)):
        bad.append("Recovery/nFault needs one low-priority alarm per fault, with unique names without a colon")

    # 4. screens: tags exist, names are unique, nothing writes except the command functions
    for view_name, view in d["views"].items():
        names = [c["meta"]["name"] for c in components(view)]
        bad += [f"{view_name}: name {n} used twice" for n in {n for n in names if names.count(n) > 1}]
        width, height = view["props"]["defaultSize"]["width"], view["props"]["defaultSize"]["height"]
        for item in components(view):
            where = f"{view_name}/{item['meta']['name']}"
            box = item.get("position")
            if box and (box["x"] < 0 or box["x"] + box["width"] > width or box["y"] + box["height"] > height):
                bad.append(f"{where} is outside the screen")
            for prop, expression in expressions(item):
                bad += [f"{where} uses missing tag {t}" for t in TAG.findall(expression) if t not in tags]
                if len(TAG.findall(expression)) != expression.count(build.PROVIDER):
                    bad.append(f"{where} {prop} has a tag path outside {build.FOLDER}")
            for event, script in scripts(item):
                call = re.fullmatch(r'faultcell\.(command|jog)\("(\w+)"(?:, (True|False))?\)', script)
                if not call or f"Hmi/{call[2]}" not in commands:
                    bad.append(f"{where} {event} runs an unexpected script: {script}")
            if item["type"] == "ia.display.view" and item["props"]["path"] not in d["views"]:
                bad.append(f"{where} embeds a missing view")
            if item["type"] == "ia.navigation.link" and item["props"]["url"] not in d["pages"]:
                bad.append(f"{where} links to a missing page")
    bad += [f"page {u} opens a missing view" for u, p in d["pages"].items() if p["viewPath"] not in d["views"]]

    # 5. every button works in exactly the states where the PLC and SPEC.md accept the command
    spec = states_in_spec(d["spec"], enums)
    unknown = set(spec) - set(SPEC_NAMES) - {"jog"}
    if unknown or not spec:
        bad.append(f"SPEC.md lists commands this check does not know: {sorted(unknown)}")
    on_screen = set()
    for view_name, view in d["views"].items():
        for item in components(view):
            if item["type"] != "ia.input.button":
                continue
            field, where = item["meta"]["name"], f"{view_name}/{item['meta']['name']}"
            on_screen.add(field)
            gate = dict(expressions(item)).get("props.enabled")
            if not gate:
                bad.append(f"{where} can be pressed in every state")
                continue
            works = {s for s, n in enums["E_State"].items() if evaluate(gate, {"Hmi/nState": n, "Di/xRelayOn": True})}
            if evaluate(gate, {"Hmi/nState": None, "Di/xRelayOn": True}):
                bad.append(f"{where} can be pressed without a PLC connection")
            if field.startswith("xJog"):
                accepted = [("SPEC.md", spec.get("jog"))]
                if evaluate(gate, {"Hmi/nState": enums["E_State"]["STOPPED"], "Di/xRelayOn": False}):
                    bad.append(f"{where} can be pressed with the safety relay off")
                script = dict(scripts(item))
                for event in ("dom.onMouseUp", "dom.onMouseLeave", "dom.onTouchEnd", "dom.onTouchCancel", "system.onShutdown"):
                    if not script.get(event, "").endswith("False)"):
                        bad.append(f"{where} keeps moving after {event}")
            else:
                in_spec = [v for k, v in spec.items() if SPEC_NAMES.get(k) == field]
                accepted = [("control.st", states_in_plc(d["control"], field))] + [("SPEC.md", v) for v in in_spec]
            for source, states in accepted:
                if works != states:
                    bad.append(f"{where} works in {sorted(works)}, but {source} accepts it in {sorted(states or [])}")
    bad += [f"no button for {c}" for c in sorted(commands - {"Hmi/nJogBeat"}) if c.split("/")[1] not in on_screen]  # the script writes the heartbeat

    # 6. every file listed in a resource.json exists
    for path in d["files"].rglob("resource.json"):
        bad += [f"{path.parent.name}: {f} is missing" for f in json.loads(path.read_text(encoding="utf-8"))["files"]
                if not (path.parent / f).exists()]
    return bad


if __name__ == "__main__":
    problems = check(load())
    print("\n".join(problems) or "no problems found")
    raise SystemExit(bool(problems))
