"""Runs the neutral text of an L5X file scan by scan, and compares it with two other evaluations of the same rungs:
the parsed rung tree with the PLC's own FB_Delay timing, and equations written by hand from the requirements.

python rockwell/sim.py       full comparison of FB_PanelLogic.L5X, about 20 s
Models XIC, XIO, OTE, OTU, TON, RES, MOV and branches. Behaviour from Rockwell's documentation, not from a controller.
"""
import random
import re
import sys
import xml.etree.ElementTree as ET
from itertools import product

import to_l5x
from to_l5x import ladder

SCAN_MS = 10


def parse_text(text):
    tokens = re.findall(r"[A-Z]+\([^()]*\)|[\[\],;]", text)
    if "".join(tokens) != re.sub(r"\s", "", text) or tokens[-1:] != [";"] or ";" in tokens[:-1]:
        raise ValueError(f"not neutral text: {text}")

    def leg():
        row = []
        while tokens[0] not in (",", "]", ";"):
            t = tokens.pop(0)
            if t == "[":
                legs = [leg()]
                while tokens[0] == ",":
                    tokens.pop(0)
                    legs.append(leg())
                if tokens.pop(0) != "]":
                    raise ValueError(f"branch not closed: {text}")
                row.append(("BRANCH", legs))
            else:
                op, args = t[:-1].split("(")
                row.append((op, args.split(",")))
        return row
    row = leg()
    if tokens != [";"]:
        raise ValueError(f"cannot read: {text}")
    return row


def read_l5x(text):
    """What a controller would get from the file: tags with defaults, and the rungs of both routines."""
    aoi = ET.fromstring(text).find(".//AddOnInstructionDefinition")
    tags, timers = {}, {}
    for p in aoi.findall("Parameters/Parameter"):
        tags[p.get("Name")] = False
    for t in aoi.findall("LocalTags/LocalTag"):
        if t.get("DataType") == "TIMER":
            timers[t.get("Name")] = {m.get("Name"): int(m.get("Value")) for m in t.iter("DataValueMember")}
        else:
            tags[t.get("Name")] = False
    rungs = {r.get("Name"): [(x.findtext("Comment"), x.findtext("Text")) for x in r.iter("Rung")]
             for r in aoi.findall("Routines/Routine")}
    return tags, timers, rungs, aoi.get("ExecuteEnableInFalse") == "true"


class Logix:
    def __init__(self, text, change=lambda rungs: rungs):
        self.tags, self.timers, rungs, self.run_false = read_l5x(text)
        rungs = change(rungs)
        self.logic = [parse_text(t) for _, t in rungs["Logic"]]
        self.false = [parse_text(t) for _, t in rungs.get("EnableInFalse", [])]

    def get(self, name):
        tag, _, member = name.partition(".")
        return bool(self.timers[tag][member]) if member else self.tags[tag]

    def run(self, row, power):
        for op, args in row:
            if op == "XIC":
                power = power and self.get(args[0])
            elif op == "XIO":
                power = power and not self.get(args[0])
            elif op == "BRANCH":
                power = any([self.run(leg, power) for leg in args])     # a list: every leg must run
            elif op == "OTE":
                self.put(args[0], power)
            elif op == "OTU":
                if power:
                    self.put(args[0], False)
            elif op == "MOV":
                if power:
                    tag, member = args[1].split(".")
                    self.timers[tag][member] = int(args[0])
            elif op == "RES":
                if power:
                    self.timers[args[0]].update(ACC=0, EN=0, TT=0, DN=0)
            elif op == "TON":
                t = self.timers[args[0]]
                if not power:
                    t.update(ACC=0, EN=0, TT=0, DN=0)
                elif not t["DN"]:
                    t["ACC"] += SCAN_MS if t["EN"] else 0     # the first true scan only starts the clock
                    done = t["ACC"] >= t["PRE"]
                    t.update(EN=1, DN=int(done), TT=int(not done))
            else:
                raise ValueError(f"unknown instruction {op}")
        return power

    def put(self, name, value):
        if name not in self.tags:
            raise ValueError(f"not declared: {name}")
        self.tags[name] = value

    def prescan(self):
        for row in self.logic:
            self.run(row, False)

    def scan(self, inputs, enable=True):
        self.tags.update(inputs)
        for row in (self.logic if enable else self.false if self.run_false else []):
            self.run(row, True)


class Tree:
    """The rung tree with FB_Delay exactly as in plc/control.st: it adds the task time as a floating point number."""
    def __init__(self):
        self.block, self.names, self.rungs = ladder.parse(ladder.SOURCE.read_text(encoding="utf-8"))
        self.tags = {n: False for g in ("in", "out", "var") for n, _ in self.names[g]}
        self.elapsed = {n: 0.0 for n, _ in self.names["delay"]}

    def value(self, tree, power=True):
        if tree[0] == "and":
            for p in tree[1]:
                power = self.value(p, power)
            return power
        if tree[0] == "or":
            return any([self.value(p, power) for p in tree[1]])
        if tree[0] == "contact":
            return power and self.tags[tree[1]] != tree[2]
        e = self.elapsed[tree[1]]
        e = 0.0 if not power else e + SCAN_MS / 1000 if e < tree[2] else e
        self.elapsed[tree[1]] = e
        return power and e >= tree[2]

    def scan(self, inputs):
        self.tags.update(inputs)
        for _, tree, coil in self.rungs:
            self.tags[coil] = self.value(tree)


def by_hand(i, old, stuck):
    """The requirements as equations, written without the rung file. old = outputs of the scan before."""
    rise = i["xFault"] and not old["xFaultOld"]
    safe = i["xEStopOk"] and i["xGateClosed"] and i["xRelayOn"]
    power = i["xRelayOn"] and i["xBreakerOk"]
    lamp = i["xEStopOk"] and i["xGateClosed"] and not i["xRelayOn"] and not old["xBtnStuck"]
    return {"xSafetyOk": safe, "xAxisPermit": power, "xMovePermit": power and i["xRobotHome"],
            "xRobotPermit": safe and i["xAxisAtPick"], "xResetLamp": lamp, "xBtnStuck": stuck, "xFaultRise": rise,
            "xFaultOld": i["xFault"], "xHorn": (rise or old["xHorn"]) and not i["xHornAck"],
            "xRed": i["xFault"] or not safe, "xAmber": (i["xIdle"] or lamp or stuck) and not i["xExecute"],
            "xGreen": i["xExecute"] and safe and not i["xFault"]}


# Timer phases before the scan: (contacts seen so far, Logix timer, FB_Delay time)
def phases():
    e = [0.0]
    while e[-1] < 3.0:
        e.append(e[-1] + SCAN_MS / 1000)
    return [(dict(ACC=0, EN=0, TT=0, DN=0), 0.0, False), (dict(ACC=2980, EN=1, TT=1, DN=0), e[299], False),
            (dict(ACC=2990, EN=1, TT=1, DN=0), e[300], True), (dict(ACC=3000, EN=1, TT=0, DN=1), e[301], True)]


def every_input(text, change=lambda r: r):
    """All input combinations from every earlier state. Returns (scans, first difference or None)."""
    logix, tree = Logix(text, change), Tree()
    ins = [n for n, _ in tree.names["in"]]
    coils = [c for _, _, c in tree.rungs]
    count = 0
    for old_fault, old_horn, old_stuck in product((False, True), repeat=3):
        for timer, elapsed, done in phases():
            for bits in product((False, True), repeat=len(ins)):
                inputs = dict(zip(ins, bits))
                old = {"xFaultOld": old_fault, "xHorn": old_horn, "xBtnStuck": old_stuck}
                logix.tags.update(old)
                tree.tags.update(old)
                logix.timers["fbStuck"].update(timer)
                tree.elapsed["fbStuck"] = elapsed
                logix.scan(inputs)
                tree.scan(inputs)
                hand = by_hand(inputs, old, inputs["xResetBtn"] and done)
                count += 1
                for c in coils:
                    if not logix.tags[c] == tree.tags[c] == hand[c]:
                        return count, f"{c}: L5X {logix.tags[c]}, tree {tree.tags[c]}, by hand {hand[c]} for {inputs}"
    return count, None


def random_run(text, steps=30000, seed=1, change=lambda r: r):
    """Long run without setting any state. The button is often held long enough for the timer to finish."""
    logix, tree, rnd = Logix(text, change), Tree(), random.Random(seed)
    logix.prescan()
    ins = [n for n, _ in tree.names["in"]]
    coils = [c for _, _, c in tree.rungs]
    inputs, hold, finished, was = dict.fromkeys(ins, False), 0, 0, False
    for step in range(1, steps + 1):
        for n in ins:
            if n != "xResetBtn" and rnd.random() < 0.1:
                inputs[n] = not inputs[n]
        if hold == 0:
            inputs["xResetBtn"] = not inputs["xResetBtn"]
            hold = rnd.choice((1, 5, 299, 300, 301, 302, 400)) if inputs["xResetBtn"] else rnd.randint(1, 30)
        hold -= 1
        logix.scan(inputs)
        tree.scan(inputs)
        for c in coils:
            if logix.tags[c] != tree.tags[c]:
                return step, finished, f"{c} differs at step {step}"
        finished += tree.tags["xBtnStuck"] and not was
        was = tree.tags["xBtnStuck"]
    return steps, finished, None


def mutants(rungs):
    """Every single contact swapped, every branch leg dropped, wrong presets. Yields (name, changed rungs)."""
    logic = rungs["Logic"]

    def with_text(i, new):
        return {**rungs, "Logic": logic[:i] + [(logic[i][0], new)] + logic[i + 1:]}
    for i, (_, text) in enumerate(logic):
        for m in re.finditer(r"XI[CO](?=\()", text):
            other = "XIO" if m.group() == "XIC" else "XIC"
            yield f"rung {i} swap {text[m.start():text.index(')', m.start()) + 1]}", \
                with_text(i, text[:m.start()] + other + text[m.end():])
        for m in re.finditer(r"\[([^\[\]]*)\]", text):
            legs = re.findall(r"(?:[A-Z]+\([^()]*\))+", m.group(1))
            for k, leg in enumerate(legs):
                rest = "[" + ",".join(legs[:k] + legs[k + 1:]) + "]"
                yield f"rung {i} drop leg {leg}", with_text(i, text[:m.start()] + rest + text[m.end():])
        for m in re.finditer(r"MOV\((\d+),", text):
            for wrong in (300, 2990, 3010, 30000):
                yield f"rung {i} preset {wrong}", with_text(i, text.replace(m.group(), f"MOV({wrong},"))


if __name__ == "__main__":
    source = to_l5x.OUT.read_text(encoding="utf-8")
    n, bad = every_input(source)
    print(f"every input from every state: {n} scans, difference: {bad}")
    n, finished, bad = random_run(source)
    print(f"random run: {n} scans, timer finished {finished} times, difference: {bad}")
    missed, total = [], 0
    for name, changed in mutants(read_l5x(source)[2]):
        total += 1
        if every_input(source, lambda r, c=changed: c)[1] is None and random_run(source, change=lambda r, c=changed: c)[2] is None:
            missed.append(name)
    print(f"planted errors caught: {total - len(missed)} of {total}", *missed, sep="\n  ")
    sys.exit(bool(bad or missed))
