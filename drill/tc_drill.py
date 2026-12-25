"""The same drill against a running TwinCAT PLC, over ADS, in real time.

Usage (on the TwinCAT machine): python tc_drill.py --out results.jsonl [--trial] [--repeat 2]
Each case starts with a cold PLC reset and is refused if the machine does not then look like every earlier start.
Results are appended case by case, so an interrupted run carries on where it stopped.
"""
import argparse
import json
import time
from pathlib import Path

import pyads

from drill import ROOT, build_cases, run_case
from plc import parse_types

# Must be identical before every case
START = ("Hmi.nState", "Hmi.nFirstOut", "Hmi.xHomed", "Hmi.xRobotHomed", "Hmi.nMoves", "Hmi.nSeq", "AxisSts.rPos",
         "RobotSts.xFault", "RobotSts.xAtHome", "Di.xRelayOn", "Di.xGateClosed", "Mon.xViolation", "Sim.xExposed",
         "Sim.xPersonInside", "Sim.xGateLocked", "Sim.xJam", "MAIN.fbAxis.rPhys", "MAIN.fbAxis.nErrors")


class TwinCatPlc:
    """The same three methods as LocalPlc, on the real runtime."""

    def __init__(self, types_file, net_id="127.0.0.1.1.1"):
        self.enums = parse_types(Path(types_file).read_text(encoding="utf-8"))[1]
        self.ads = pyads.Connection(net_id, 851)
        self.ads.open()

    def name(self, tag):
        return tag if tag.startswith("MAIN.") else "GVL." + tag

    def read(self, tag):
        return self.ads.read_by_name(self.name(tag))

    def write(self, tag, value):
        self.ads.write_by_name(self.name(tag), value)

    def run(self, seconds):
        time.sleep(seconds)

    def write_struct(self, group, values):
        """One ADS write for the whole structure, so the PLC never sees half of it."""
        kinds = {"x": pyads.PLCTYPE_BOOL, "n": pyads.PLCTYPE_DINT, "r": pyads.PLCTYPE_LREAL}
        layout = tuple((name, kinds[name[0]], 1) for name in values)
        self.ads.write_structure_by_name("GVL." + group, values, layout)

    def reset(self):
        """Cold reset: every PLC variable returns to its start value. Returns what the machine then looks like."""
        # Twice: an NC axis error outlives a PLC reset. The first start clears it, the second starts clean
        for _ in range(2):
            for state in (pyads.ADSSTATE_RESET, pyads.ADSSTATE_RUN):
                self.ads.write_control(state, 0, 0, pyads.PLCTYPE_INT)
                time.sleep(0.5)
            time.sleep(1.0)
        if self.ads.read_state()[0] != pyads.ADSSTATE_RUN:
            raise RuntimeError("the PLC did not start again after the reset")
        return [round(v, 1) if isinstance(v, float) else v for v in map(self.read, START)]


def trial(cases):
    """20 cases: each fault once with correct steps, then skipped and swapped steps at different moments."""
    def pick(fault, delay, kind, step=None):
        for case in cases:
            if (case["fault"], case["delay"], case["change"][0]) != (fault, delay, kind):
                continue
            steps = case["alarms"][str(FAULT_NUMBER[fault])]["steps"]
            if step is None or steps[case["change"][1]] == step:
                return case
        raise LookupError((fault, delay, kind, step))

    base = [pick(fault, (0.3, 1.0, 2.6, 3.7, 4.8)[i % 5], "none") for i, fault in enumerate(FAULT_NUMBER)]
    return base + [pick("GATE", 1.0, "omit", "CHECK_AREA_CLEAR"), pick("FOLLOWING", 1.0, "omit", "LOCK_GATE"),
                   pick("ROBOT_FAULT", 3.7, "omit", "UNLOCK_GATE"), pick("ESTOP", 2.6, "omit", "RELEASE_ESTOP"),
                   pick("OVERTRAVEL", 0.3, "omit", "HMI_HOME"), pick("BREAKER", 2.6, "omit", "CHECK_MOTOR"),
                   pick("HOME_FAILED", 1.0, "swap", "LOCK_GATE"), pick("VISION_TIMEOUT", 4.8, "swap", "HMI_CLEAR")]


def once(cases, spread):
    """Correct steps at every moment. Every other variant once, the moment rotating within each fault.
    `spread` False gives one case per fault with the correct steps, for repeating."""
    picked, seen = [], {}
    moments = sorted({c["delay"] for c in cases})
    for case in cases:
        kind = case["change"][0]
        if not spread:
            if kind == "none" and case["delay"] == moments[list(FAULT_NUMBER).index(case["fault"]) % len(moments)]:
                picked.append(case)
        elif kind == "none":
            picked.append(case)
        else:
            variant = (case["fault"], case["change"])
            if variant not in seen:
                seen[variant] = sum(f == case["fault"] for f, _ in seen) % len(moments)
            if case["delay"] == moments[seen[variant]]:
                picked.append(case)
    return picked


def key(row):
    return json.dumps([row["fault"], row["delay"], list(row["change"])])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--trial", action="store_true")
    parser.add_argument("--once", action="store_true", help="correct steps at all moments, other variants once")
    parser.add_argument("--each-fault", action="store_true", help="one correct-step case per fault, to repeat")
    parser.add_argument("--only", help="one fault name")
    parser.add_argument("--repeat", type=int, default=1)
    args = parser.parse_args()
    alarms = json.loads((ROOT / "alarms.json").read_text(encoding="utf-8"))
    global FAULT_NUMBER
    enums = parse_types((ROOT / "plc/types.st").read_text(encoding="utf-8"))[1]
    FAULT_NUMBER = {name: number for number, name in enums["E_Fault"].items() if number}
    cases = build_cases(alarms, enums, "", quick=False)
    if args.trial:
        cases = trial(cases)
    rows = []
    if args.out.exists():
        rows = list(map(json.loads, args.out.read_text().splitlines()))
    done = {(r["round"], key(r)) for r in rows if r["result"] != "BAD_START"}
    if args.once:
        have = {(r["fault"], tuple(r["change"])) for r in rows if r["result"] != "BAD_START"}
        cases = [c for c in once(cases, True) if c["change"][0] == "none" or (c["fault"], c["change"]) not in have]
    if args.each_fault:
        cases = once(cases, False)
    if args.only:
        cases = [c for c in cases if c["fault"] == args.only]
    plc, first_start = TwinCatPlc(ROOT / "plc/types.st"), None
    for round_ in range(args.repeat):
        for case in cases:
            if (round_, key(case)) in done:
                continue
            began = time.time()
            start = plc.reset()
            first_start = first_start or start
            if start != first_start:
                row = {**{k: case[k] for k in ("fault", "delay", "change")}, "result": "BAD_START",
                       "detail": {n: [a, b] for n, a, b in zip(START, first_start, start) if a != b}}
            else:
                row = run_case(case, plc)
            row.update(round=round_, seconds=round(time.time() - began, 1))
            with args.out.open("a") as f:
                f.write(json.dumps(row) + "\n")
            print(json.dumps(row), flush=True)


if __name__ == "__main__":
    main()
