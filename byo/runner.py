"""Bring your own cell: drill written alarm recovery steps on any Structured Text machine.

Usage (Linux/WSL):  python3 byo/runner.py MACHINE.json [--so OUT.so] [--json RESULTS.json]
Exit code 0 = pass, 1 = fail, 2 = the machine file or the build is wrong.

Your Structured Text must have:
  PROGRAM MAIN, called once per 10 ms scan. It runs your control code AND your simulation.
  One VAR_GLOBAL block whose variables are STRUCTs of BOOL, DINT or LREAL only.
  An enum of alarms, 0 = no alarm, every value written out, and a DINT tag showing the current one.
  Timers that count scans. Wall-clock timers (TON) do not follow simulated time.

MACHINE.json (paths are relative to it):
  sources       folder with your .st files
  alarm_tag     e.g. "Hmi.nAlarm"
  alarm_enum    e.g. "E_Alarm"
  start         step names that bring a freshly powered machine into production
  restart       step names done after the written steps, e.g. ["HMI_START"]
  running       condition that is true in production
  progress      DINT tag that counts finished parts
  busy          optional condition: wait while true before the next step
  delays        seconds after production starts at which the fault is injected
  steps         {step name: [actions]}. [] = the person only looks, the simulation does not change
  faults        {alarm name: [actions]}, or {cause name: {"alarm": name, "do": [actions]}}
  alarms        {alarm name: [step names, as written for the operator]}
  unsafe        [{"name": text, "when": condition, "only_as_written": true or false}]

action:     {"set": tag, "to": value} | {"pulse": tag, "seconds": s} | {"wait": s}
            {"hold": tag, "until": condition, "timeout": s} | {"require": condition, "else": text}
condition:  {tag: value, tag: {">": number}}  all must hold; a list of these means any of them

unsafe is checked every scan. By default a hit always fails. With only_as_written it fails only
when the steps were followed exactly: use it for a person hurting himself by skipping a step.
"""
import argparse
import json
import operator
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "drill"))
from plc import CYCLE, LocalPlc, parse_types  # noqa: E402  the existing PLC access, nothing cell specific

TOOLS = Path(os.environ.get("FAULTCELL_TOOLS", Path.home() / "faultcell-tools"))
RUSTY = Path(os.environ.get("RUSTY_DIR", TOOLS / "rusty"))
STD = RUSTY / "std/usr/lib/x86_64-linux-gnu"
OPS = {">": operator.gt, "<": operator.lt, ">=": operator.ge, "<=": operator.le, "!=": operator.ne}
ACTIONS = ("set", "pulse", "wait", "hold", "require")
SETTLE_TIMEOUT = 30.0


class CannotDo(Exception):
    """A real person could not carry out this step."""


class BadMachine(Exception):
    """The machine file or the build is wrong."""


def load(path):
    path = Path(path).resolve()
    machine = json.loads(path.read_text(encoding="utf-8"))
    machine["sources"] = str(path.parent / machine.get("sources", "."))
    machine["faults"] = {name: f if isinstance(f, dict) else {"alarm": name, "do": f}
                         for name, f in machine.get("faults", {}).items()}
    return machine


def source_text(machine):
    files = sorted(Path(machine["sources"]).glob("*.st"))
    if not files:
        raise BadMachine(f"no .st files in {machine['sources']}")
    return files, "\n".join(f.read_text(encoding="utf-8") for f in files)


def build(machine, so):
    """Compile the .st files with RuSTy into a shared library."""
    files, _ = source_text(machine)
    if not STD.is_dir():
        subprocess.run(["dpkg-deb", "-x", str(RUSTY / "stdlib.deb"), str(RUSTY / "std")], check=True)
    done = subprocess.run([str(RUSTY / "plc"), "--shared", "--linker=cc", "-o", str(so), *map(str, files),
                           "-i", str(RUSTY / "std/usr/share/plc/include/*.st"), "-L", str(STD),
                           "-l", "iec61131std"], capture_output=True, text=True)
    if done.returncode:
        raise BadMachine("build failed:\n" + done.stdout + done.stderr)


def validate(machine):
    """Catch typos in the machine file before any drill runs. Returns the alarm enum."""
    missing = [k for k in ("alarm_tag", "alarm_enum", "start", "running", "progress", "steps",
                           "faults", "alarms", "unsafe") if k not in machine]
    if missing:
        raise BadMachine(f"missing keys: {', '.join(missing)}")
    try:
        layout, enums = parse_types(source_text(machine)[1])
    except (KeyError, AttributeError) as error:
        raise BadMachine(f"cannot read the globals: only STRUCTs of BOOL, DINT, LREAL ({error})")
    tags = {f"{group}.{field}" for group, struct in layout.items() for field, _ in struct._fields_}
    errors = []

    def tag(name):
        if name not in tags:
            errors.append(f"unknown tag {name!r}")

    def condition(cond):
        for part in cond if isinstance(cond, list) else [cond]:
            for name, want in part.items():
                tag(name)
                if isinstance(want, dict) and not set(want) <= set(OPS):
                    errors.append(f"unknown comparison in {want}")

    def actions(where, items):
        for action in items:
            kinds = [k for k in ACTIONS if k in action]
            if len(kinds) != 1:
                errors.append(f"{where}: bad action {action}")
                continue
            if kinds[0] in ("set", "pulse", "hold"):
                tag(action[kinds[0]])
            if kinds[0] == "set" and "to" not in action:
                errors.append(f"{where}: set needs 'to'")
            if kinds[0] == "require":
                condition(action["require"])
            if kinds[0] == "hold":
                if "until" not in action:
                    errors.append(f"{where}: hold needs 'until'")
                condition(action.get("until", {}))

    tag(machine["alarm_tag"])
    tag(machine["progress"])
    condition(machine["running"])
    condition(machine.get("busy", []))
    for rule in machine["unsafe"]:
        if "name" not in rule or "when" not in rule:
            errors.append(f"unsafe rule needs 'name' and 'when': {rule}")
        condition(rule.get("when", {}))
    for name, items in machine["steps"].items():
        actions(name, items)
    names = set(enums.get(machine["alarm_enum"], {}).values()) - {"NONE"}
    if not names:
        errors.append(f"no alarm enum {machine['alarm_enum']!r}")
    for name, fault in machine["faults"].items():
        if "do" not in fault or "alarm" not in fault:
            errors.append(f"fault {name}: needs 'alarm' and 'do'")
            continue
        actions(name, fault["do"])
        if fault["alarm"] not in names:
            errors.append(f"fault {name}: no alarm {fault['alarm']!r}")
    errors += [f"steps written for unknown alarm {a!r}" for a in machine["alarms"] if a not in names]
    used = machine["start"] + machine.get("restart", []) + [s for v in machine["alarms"].values() for s in v]
    errors += [f"step {s!r} is not defined under 'steps'" for s in dict.fromkeys(used)
               if s not in machine["steps"]]
    if errors:
        raise BadMachine("\n".join(errors))
    return enums[machine["alarm_enum"]]


class Cell:
    """One freshly powered PLC, the operator's actions on it, and the unsafe monitor."""

    def __init__(self, machine, so):
        types = Path(so).with_suffix(".types.st")
        self.m = machine
        self.plc = LocalPlc(so, types)
        self.hits = {}  # name of unsafe rule -> only_as_written

    def holds(self, cond):
        def one(part):
            for tag, want in part.items():
                value = self.plc.read(tag)
                if not (all(OPS[o](value, n) for o, n in want.items()) if isinstance(want, dict)
                        else value == want):
                    return False
            return True
        return any(one(part) for part in (cond if isinstance(cond, list) else [cond]))

    def run(self, seconds):
        for _ in range(max(1, round(seconds / CYCLE))):
            self.plc.run(CYCLE)
            for rule in self.m["unsafe"]:
                if self.holds(rule["when"]):
                    self.hits[rule["name"]] = rule.get("only_as_written", False)

    def apply(self, actions):
        for a in actions:
            if "set" in a:
                self.plc.write(a["set"], a["to"])
            elif "wait" in a:
                self.run(a["wait"])
            elif "pulse" in a:
                self.plc.write(a["pulse"], True)
                self.run(a.get("seconds", 0.05))
                self.plc.write(a["pulse"], False)
            elif "require" in a:
                if not self.holds(a["require"]):
                    raise CannotDo(a.get("else", f"needs {a['require']}"))
            elif "hold" in a:
                self.plc.write(a["hold"], True)
                waited = 0.0
                while not self.holds(a["until"]) and waited < a.get("timeout", 10.0):
                    self.run(0.05)
                    waited += 0.05
                self.plc.write(a["hold"], False)

    def step(self, name):
        self.apply(self.m["steps"][name])
        quiet, waited = 0.0, 0.0
        while quiet < 0.3:
            if waited >= SETTLE_TIMEOUT:
                raise CannotDo("machine did not settle")
            self.run(0.05)
            waited += 0.05
            busy = "busy" in self.m and self.holds(self.m["busy"])
            quiet = 0.0 if busy else quiet + 0.05

    def producing(self, parts=2, timeout=20.0):
        goal, waited = self.plc.read(self.m["progress"]) + parts, 0.0
        while waited < timeout:
            self.run(0.05)
            waited += 0.05
            if not self.holds(self.m["running"]):
                return False
            if self.plc.read(self.m["progress"]) >= goal:
                return True
        return False


def run_case(case):
    """One drill. case = {machine, so, names, fault, delay, change}."""
    m, names = case["machine"], case["names"]
    cell = Cell(m, case["so"])
    out = {k: case[k] for k in ("fault", "delay", "change")}
    kind, *where = case["change"]

    def finish(result, detail=""):
        counted = [n for n, only_as_written in cell.hits.items() if kind == "none" or not only_as_written]
        if counted:
            result, detail = "UNSAFE", "; ".join(counted)
        exposed = [n for n in cell.hits if n not in counted]
        return {**out, "result": result, "detail": detail, "exposed": exposed}

    try:
        for name in m["start"]:
            cell.step(name)
    except CannotDo as error:
        return finish("SETUP_FAILED", str(error))
    if not cell.producing():
        return finish("SETUP_FAILED", "did not reach production")

    fault = m["faults"][case["fault"]]
    cell.run(case["delay"])
    alarm, step = 0, "fault injection"
    try:
        cell.apply(fault["do"])
        waited = 0.0
        while not alarm and waited < m.get("alarm_timeout", 30.0):
            cell.run(0.05)
            waited += 0.05
            alarm = cell.plc.read(m["alarm_tag"])
        if not alarm:
            return finish("NO_ALARM", "fault injected, no alarm shown")
        out["alarm"] = names.get(alarm, str(alarm))
        if out["alarm"] not in m["alarms"]:
            return finish("STUCK", "alarm has no written steps")
        steps = list(m["alarms"][out["alarm"]])
        if where and (where[0] + (kind == "swap")) >= len(steps):
            return finish("SKIPPED", "shown alarm has fewer steps")
        if kind == "omit":
            steps.pop(where[0])
        elif kind == "swap":
            i = where[0]
            steps[i], steps[i + 1] = steps[i + 1], steps[i]
        step = "after the fault"
        for step in steps + m.get("restart", []):
            cell.step(step)
            shown = cell.plc.read(m["alarm_tag"])
            if shown not in (alarm, 0):  # the operator would now be reading other instructions
                return finish("STUCK", f"{step}: screen changed to {names.get(shown, shown)}")
    except CannotDo as error:
        return finish("STUCK", f"{step}: {error}")
    if not cell.producing():
        shown = cell.plc.read(m["alarm_tag"])
        return finish("STUCK", "did not return to production"
                      + (f", alarm {names.get(shown, shown)}" if shown else ""))
    return finish("OK")


def build_cases(machine, names, so, quick=False):
    cases = []
    for fault, spec in machine["faults"].items():
        count = len(machine["alarms"].get(spec["alarm"], []))
        changes = [("none",)]
        if not quick:
            changes += [("omit", i) for i in range(count)] + [("swap", i) for i in range(count - 1)]
        cases += [{"machine": machine, "so": str(so), "names": names, "fault": fault, "delay": d,
                   "change": c} for c in changes for d in machine.get("delays", [0.2])]
    return cases


def drill(machine, so=None, quick=False, workers=None):
    """Build, run every drill, return (results, alarm names)."""
    names = validate(machine)
    with tempfile.TemporaryDirectory() as tmp:
        so = Path(so or Path(tmp) / "cell.so").resolve()
        build(machine, so)
        so.with_suffix(".types.st").write_text(source_text(machine)[1], encoding="utf-8")
        os.environ["LD_LIBRARY_PATH"] = str(STD)  # read by the new processes when they start
        # A new process per case gives every drill a PLC that has just been switched on
        with ProcessPoolExecutor(workers or min(6, os.cpu_count() or 1), mp_context=get_context("spawn"),
                                 max_tasks_per_child=1) as pool:
            return list(pool.map(run_case, build_cases(machine, names, so, quick))), names


def report(results, machine, names):
    """Print the summary. Returns True on pass."""
    good = True
    drilled = {f["alarm"] for f in machine["faults"].values()}
    for name in names.values():
        if name != "NONE" and name not in drilled:
            print(f"{name}: NOT DRILLED, no fault raises it")
            good = False
    for fault, spec in machine["faults"].items():
        mine = [r for r in results if r["fault"] == fault]
        base = [r for r in mine if r["change"][0] == "none"]
        bad = [r for r in base if r["result"] != "OK"]
        good &= not bad
        print(f"{fault}: " + ("OK" if not bad else
                              f"{bad[0]['result']} {bad[0]['detail']}  [{len(bad)} of {len(base)} moments]"))
        for wrong in sorted({r["alarm"] for r in base if r.get("alarm") not in (None, spec["alarm"])}):
            print(f"    FAIL: shown as {wrong}, expected {spec['alarm']}")
            good = False
        shown = next((r["alarm"] for r in base if "alarm" in r), spec["alarm"])
        steps = machine["alarms"].get(shown, [])
        for i, step in enumerate(steps):
            omitted = [r for r in mine if r["change"] == ("omit", i)]
            if omitted and not bad and all(r["result"] == "OK" and not r["exposed"] for r in omitted):
                note = ("look-only step, the simulation cannot test it" if not machine["steps"][step]
                        else "REVIEW: not required by the machine")
                print(f"    {step}: {note}")
        for change in dict.fromkeys(r["change"] for r in mine if r["change"][0] != "none"):
            if change[1] >= len(steps):  # the wrong alarm was shown and it has fewer steps
                continue
            hit = [r for r in mine if r["change"] == change]
            verb = f"{'left out' if change[0] == 'omit' else 'swapped with next'}: {steps[change[1]]}"
            unsafe = [r for r in hit if r["result"] == "UNSAFE"]
            exposed = [r for r in hit if r["exposed"]]
            if unsafe:
                good = False
                print(f"    UNSAFE when {verb}: {unsafe[0]['detail']}")
            elif exposed:
                print(f"    matters, {verb} exposes: {'; '.join(exposed[0]['exposed'])}")
    print(f"{len(results)} drills. {'PASS' if good else 'FAIL'}")
    return good


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("machine", type=Path)
    parser.add_argument("--so", type=Path, help="keep the compiled library here")
    parser.add_argument("--json", type=Path)
    parser.add_argument("--quick", action="store_true", help="skip the left-out and swapped steps")
    args = parser.parse_args(argv)
    try:
        machine = load(args.machine)
        results, names = drill(machine, args.so, args.quick)
    except (BadMachine, OSError, json.JSONDecodeError) as error:
        print(error, file=sys.stderr)
        return 2
    good = report(results, machine, names)
    if args.json:
        args.json.write_text(json.dumps(results, indent=1), encoding="utf-8")
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
