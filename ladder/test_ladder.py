"""PC checks of the ladder source and its PLCopen export. The comparison on the PLC is twincat/check_ladder.ps1."""
import itertools
import random
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import ladder  # noqa: E402

TEXT = ladder.SOURCE.read_text(encoding="utf-8")
BLOCK, NAMES, RUNGS = ladder.parse(TEXT)
INS, OUTS = [n for n, _ in NAMES["in"]], [n for n, _ in NAMES["out"]]
TS = 0.01


class Scan:
    """Runs rungs top to bottom like a PLC, with timers counted in scans."""
    def __init__(self, rungs):
        self.rungs, self.v, self.t = rungs, {}, {}

    def solve(self, tree, power=True):
        if tree[0] == "contact":
            return power and self.v.get(tree[1], False) != tree[2]
        if tree[0] == "and":
            for p in tree[1]:
                power = self.solve(p, power)
            return power
        if tree[0] == "or":
            return any([self.solve(p, power) for p in tree[1]])
        self.t[tree[1]] = self.t.get(tree[1], 0) + 1 if power else 0
        return power and self.t[tree[1]] * TS >= tree[2] - 1e-9

    def step(self, inputs):
        self.v.update(inputs)
        for _, tree, coil in self.rungs:
            self.v[coil] = self.solve(tree)
        return {n: self.v[n] for n in OUTS}


class Expected:
    """The behaviour written by hand from the description, not from the rungs."""
    def __init__(self):
        self.horn = self.fault = self.stuck = False
        self.held = 0

    def step(self, i):
        safe = i["xEStopOk"] and i["xGateClosed"] and i["xRelayOn"]
        lamp = i["xEStopOk"] and i["xGateClosed"] and not i["xRelayOn"] and not self.stuck
        self.held = self.held + 1 if i["xResetBtn"] else 0
        self.stuck = self.held >= 300
        if i["xFault"] and not self.fault:
            self.horn = True
        if i["xHornAck"]:
            self.horn = False
        self.fault = i["xFault"]
        drive = i["xRelayOn"] and i["xBreakerOk"]
        return {"xSafetyOk": safe, "xAxisPermit": drive, "xMovePermit": drive and i["xRobotHome"],
                "xRobotPermit": safe and i["xAxisAtPick"], "xResetLamp": lamp, "xBtnStuck": self.stuck,
                "xHorn": self.horn, "xRed": i["xFault"] or not safe,
                "xAmber": (i["xIdle"] or lamp or self.stuck) and not i["xExecute"],
                "xGreen": i["xExecute"] and safe and not i["xFault"]}


def steps(seed=1, n=20000):
    for bits in itertools.product([False, True], repeat=len(INS)):
        yield dict(zip(INS, bits))
    rnd = random.Random(seed)
    now = {n: False for n in INS}
    for k in range(n):
        if k % 9 == 0:
            now = {n: rnd.random() < 0.5 for n in INS}
        yield {**now, "xResetBtn": now["xResetBtn"] or k % 2000 < 700}


def differences(rungs):
    a, b = Scan(rungs), Expected()
    return sum(a.step(i) != b.step(i) for i in steps())


def from_xml(text):
    """Rebuilds the rungs from the XML by walking back from each coil to the power rail."""
    ns = {"p": "http://www.plcopen.org/xml/tc6_0200"}
    body = ET.fromstring(text.encode()).find(".//p:LD", ns)
    parts = {e.get("localId"): e for e in body if e.get("localId")}

    def tag(e):
        return e.tag.split("}")[1]

    def back(node):
        paths = []
        for c in node.findall("p:connection", ns):
            e = parts[c.get("refLocalId")]
            if tag(e) == "leftPowerRail":
                paths.append(("and", []))
                continue
            if tag(e) == "contact":
                me = ("contact", e.find("p:variable", ns).text, e.get("negated") == "true")
                feed = e.find("p:connectionPointIn", ns)
            else:
                pins = {v.get("formalParameter"): v.find("p:connectionPointIn", ns)
                        for v in e.findall("p:inputVariables/p:variable", ns)}
                preset = parts[pins["rTime"].find("p:connection", ns).get("refLocalId")]
                me = ("delay", e.get("instanceName"), float(preset.find("p:expression", ns).text))
                feed = pins["xIn"]
            paths.append(("and", [back(feed), me]))
        return ("or", paths)
    return [("", back(e.find("p:connectionPointIn", ns)), e.find("p:variable", ns).text)
            for e in body if tag(e) == "coil"]


def test_rungs_do_what_the_description_says():
    assert differences(RUNGS) == 0


def test_exported_xml_holds_the_same_logic():
    rungs = from_xml(ladder.to_xml(BLOCK, NAMES, RUNGS))
    assert [c for _, _, c in rungs] == [c for _, _, c in RUNGS]
    assert differences(rungs) == 0


@pytest.mark.parametrize("old, new", [
    ("xEStopOk & xGateClosed & xRelayOn -> xSafetyOk", "xEStopOk & xGateClosed -> xSafetyOk & xRelayOn"),
    ("(xFaultRise | xHorn) & !xHornAck", "xFaultRise & !xHornAck"),
    ("fbStuck(3.0)", "fbStuck(3.5)"),
    ("xExecute & xSafetyOk & !xFault -> xGreen", "xExecute & !xFault -> xGreen"),
    ("xAxisPermit & xRobotHome", "xAxisPermit | xRobotHome"),
    ("xFault | !xSafetyOk", "xFault | xSafetyOk"),
])
def test_planted_mistakes_are_seen(old, new):
    assert TEXT.count(old) == 1
    try:
        rungs = ladder.parse(TEXT.replace(old, new))[2]
    except SystemExit:
        return   # refused by the reader, also fine
    assert differences(rungs) > 0


@pytest.mark.parametrize("extra, message", [
    ("rung a\nxNope -> xRed2", "not declared"),
    ("rung a\nxFault -> xRed", "more than one rung"),
    ("rung a\nxFault -> xIdle", "writes an input"),
])
def test_bad_source_is_refused(extra, message):
    with pytest.raises(SystemExit, match=message):
        ladder.parse(TEXT + "\n" + extra)
