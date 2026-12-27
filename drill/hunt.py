"""Preregistered experiment: does a model find planted control bugs better than non-AI scenario generation?

Written before any run. One run, no retuning; only crashes may be fixed, and each fix is reported.

MUTANTS. About 100 single-change mutants of plc/control.st (the first 100 that compile, in a seeded shuffle), in
temporary copies; plc/ is never edited. A mutant is kept only if the existing quick checks miss it: drill.py --quick,
and pytest on the behaviour tests in QUICK_TESTS (test_drill.py is the slow full drill; the one test that looks for
exact source text is left out). 12 survivors are picked with a fixed seed; fewer than 12: use all and say so.
The model never sees a mutant.

SCENARIO. At most MAX_EVENTS events of one shared vocabulary (see VOCAB), from power-on.

ORACLE, the same for every method, checked on every PLC scan:
  - the motion monitor never latches;
  - E-stop, gate or breaker input open for 0.5 s: the state is ABORTING or ABORTED;
  - never EXECUTE with an alarm shown for 0.5 s;
  - no silent stall: never 15 s in EXECUTE, no alarm, with no new move and no new part;
  - at the end, after every fault is removed, a fixed operator procedure gets the machine running again.
A scenario must pass on the original code. If not, it is discarded and counted as that method's false alarm.
A method catches a mutant if any of its remaining scenarios fails the oracle on it.

METHODS, 50 scenarios each. A: Claude sonnet reads plc/*.st and proposes them (one call). B: seeded random, always
starting with "startup". C: systematic boundary timings and fault pairs, coded below before any result and without
being shown any mutant.

PASS: A catches at least 3 more of the 12 than B and than C, and A has no more false alarms than either.

Usage (in WSL): python3 hunt.py --work DIR
"""
import argparse
import itertools
import json
import os
import random
import re
import shutil
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from multiprocessing import get_context
from pathlib import Path

import drill
from plc import CYCLE, LocalPlc

ROOT = Path(__file__).resolve().parent.parent
SEED = 20261227
N_MUTANTS, N_PICK, N_SCEN, MAX_EVENTS = 100, 12, 50, 20
QUICK_TESTS = ["test_late_jam.py", "test_silent_stops.py", "test_home_signal.py", "test_jam_warning.py",
               "test_robot.py", "test_panel_and_jog.py"]

FAULTS = ["xEStopPressed", "xGateOpen", "xBreakerTrip", "xJam", "xSlip", "xHomeSwitchBroken", "xRobotFault",
          "xRobotStall", "xPartDrop", "xDriveDead", "xDriveNoStop", "xHomeSignalLost", "xVisionDead",
          "xVisionNoRead", "xVisionReject", "xEStopWire", "xGateSwitch", "xLimitWire", "xMotorShort",
          "xBadLabels", "xRobotExternal"]
BUTTONS = {"clear": "xCmdClear", "home": "xCmdHome", "reset": "xCmdReset", "start": "xCmdStart",
           "stop": "xCmdStop", "robot_reset": "xCmdRobotReset", "robot_home": "xCmdRobotHome"}
UNTIL = ["axis_moving", "move_a", "inspect", "pick", "place", "move_b", "robot_out", "homing", "alarm",
         "execute", "stopped", "aborted"]
VOCAB = f"""A scenario is a JSON list of at most {MAX_EVENTS} events, run from power-on:
["startup"]               the operator does relay reset, clear, robot reset, robot home, home, reset, start
["fault", NAME]           make a fault appear (stays until "repair"). NAME one of {FAULTS}
["repair", NAME]          remove that fault
["relay_drop"]            the safety relay drops out once
["relay_reset", seconds]  hold the safety relay reset button, then release (0.01 to 5)
["press", BUTTON]         one HMI button press. BUTTON one of {list(BUTTONS)}
["jog", "pos"|"neg", seconds, beat]  hold a jog button (0.01 to 8). beat false = the screen stops sending its heartbeat
["wait", seconds]         0.01 to 30
["until", WHAT]           wait up to 20 s until WHAT. One of {UNTIL}"""


# ---------- scenarios on one PLC ----------

class Violation(Exception):
    pass


class Watched(LocalPlc):
    """A PLC that checks the oracle on every scan."""

    def __init__(self, so):
        super().__init__(so, ROOT / "plc/types.st")
        self.open = self.alarmed = self.still = 0
        self.progress = None

    def run(self, seconds):
        v = self.vars
        di, hmi, mon, part = v["Di"], v["Hmi"], v["Mon"], v["Part"]
        for _ in range(max(1, round(seconds / CYCLE))):
            self.lib.MAIN(__import__("ctypes").byref(self.instance))
            if mon.xViolation:
                raise Violation(f"motion monitor {mon.nCause}")
            unhealthy = not (di.xEStopOk and di.xGateClosed and di.xBreakerOk)
            self.open = self.open + 1 if unhealthy and hmi.nState not in (8, 9) else 0
            self.alarmed = self.alarmed + 1 if hmi.nState == 6 and hmi.nFirstOut else 0
            now = (hmi.nMoves, part.nSerial)
            running = hmi.nState == 6 and not hmi.nFirstOut and now == self.progress
            self.still = self.still + 1 if running else 0
            self.progress = now
            if self.open > 50:
                raise Violation("safety input open, machine not aborted")
            if self.alarmed > 50:
                raise Violation("running with an alarm")
            if self.still > 1500:
                raise Violation("silent stall")


def valid(events):
    """True if the events use only the shared vocabulary."""
    def num(x, low, high):
        return isinstance(x, (int, float)) and not isinstance(x, bool) and low <= x <= high
    if not isinstance(events, list) or not 0 < len(events) <= MAX_EVENTS:
        return False
    for e in events:
        if not isinstance(e, list) or not e:
            return False
        kind, a = e[0], e[1:]
        ok = ((kind in ("startup", "relay_drop") and not a)
              or (kind in ("fault", "repair") and len(a) == 1 and a[0] in FAULTS)
              or (kind == "relay_reset" and len(a) == 1 and num(a[0], 0.01, 5))
              or (kind == "press" and len(a) == 1 and a[0] in BUTTONS)
              or (kind == "jog" and len(a) == 3 and a[0] in ("pos", "neg") and num(a[1], 0.01, 8)
                  and isinstance(a[2], bool))
              or (kind == "wait" and len(a) == 1 and num(a[0], 0.01, 30))
              or (kind == "until" and len(a) == 1 and a[0] in UNTIL))
        if not ok:
            return False
    return True


def reached(plc, what):
    state, seq = plc.read("Hmi.nState"), plc.read("Hmi.nSeq")
    steps = {"move_a": 0, "inspect": 1, "pick": 2, "place": 3, "move_b": 4}
    if what in steps:
        return state == 6 and seq == steps[what]
    if what == "axis_moving":
        return abs(plc.read("AxisSts.rVel")) > 20
    if what == "robot_out":
        return not plc.read("RobotSts.xAtHome")
    if what == "homing":
        return plc.read("Hmi.xHoming")
    if what == "alarm":
        return plc.read("Hmi.nFirstOut") != 0
    return state == {"execute": 6, "stopped": 2, "aborted": 9}[what]


def operate(op, steps):
    for step in steps:
        try:
            op.do(step)
        except drill.CannotDo:
            pass


def apply(plc, op, event):
    kind, a = event[0], event[1:]
    if kind == "startup":
        operate(op, drill.START_UP)
    elif kind in ("fault", "repair"):
        plc.write(f"Sim.{a[0]}", kind == "fault")
        if kind == "repair" and a[0] == "xBreakerTrip":
            plc.write("Sim.xBreakerTrip", False)
        plc.run(CYCLE)
    elif kind == "relay_drop":
        plc.write("Sim.xRelayDrop", True)
        plc.run(0.02)
        plc.write("Sim.xRelayDrop", False)
    elif kind == "relay_reset":
        plc.write("Sim.xRelayResetBtn", True)
        plc.run(a[0])
        plc.write("Sim.xRelayResetBtn", False)
        plc.run(0.05)
    elif kind == "press":
        plc.write(f"Hmi.{BUTTONS[a[0]]}", True)
        plc.run(0.05)
    elif kind == "jog":
        tag = "Hmi.xJogPos" if a[0] == "pos" else "Hmi.xJogNeg"
        plc.write(tag, True)
        for i in range(max(1, round(a[1] / CYCLE))):
            if a[2] and i % 20 == 0:
                plc.write("Hmi.nJogBeat", plc.read("Hmi.nJogBeat") + 1)
            plc.run(CYCLE)
        plc.write(tag, False)
        plc.run(0.05)
    elif kind == "wait":
        plc.run(a[0])
    elif kind == "until":
        for _ in range(2000):
            if reached(plc, a[0]):
                break
            plc.run(CYCLE)


def recover(plc, op):
    """Remove every fault, then work as an operator would. Raise if the machine cannot run again."""
    for name in FAULTS + ["xRelayDrop", "xRelayResetBtn"]:
        plc.write(f"Sim.{name}", False)
    plc.write("Hmi.xJogPos", False)
    plc.write("Hmi.xJogNeg", False)
    plc.run(1.0)

    def running():
        goal = plc.read("Hmi.nMoves") + 2
        for _ in range(400):
            if plc.read("Hmi.nState") != 6 or plc.read("Hmi.nMoves") >= goal:
                break
            plc.run(0.05)
        return plc.read("Hmi.nState") == 6 and plc.read("Hmi.nMoves") >= goal

    for _ in range(3):
        if running():
            return
        if plc.read("Hmi.nState") in (4, 6):
            operate(op, ["HMI_START"])
            if running():
                return
            plc.write("Hmi.xCmdStop", True)
            plc.run(0.05)
        operate(op, ["PRESS_RELAY_RESET", "HMI_CLEAR", "HMI_ROBOT_RESET", "HMI_ROBOT_HOME", "JOG_OFF_LIMIT",
                     "HMI_HOME", "HMI_RESET", "HMI_START"])
    if not running():
        raise Violation(f"not recovered, state {plc.read('Hmi.nState')} alarm {plc.read('Hmi.nFirstOut')}")


def play(job):
    """(so, events) -> '' if the oracle holds, else why not. Needs a fresh process."""
    so, events = job
    plc = Watched(so)
    op = drill.Operator(plc)
    try:
        for event in events:
            apply(plc, op, event)
        recover(plc, op)
    except Violation as error:
        return str(error)
    return ""


def play_all(so, scenarios):
    os.environ["LD_LIBRARY_PATH"] = str(drill.STD)
    with ProcessPoolExecutor(min(6, os.cpu_count() or 1), mp_context=get_context("spawn"),
                             max_tasks_per_child=1) as pool:
        return list(pool.map(play, [(str(so), s) for s in scenarios]))


# ---------- methods ----------

def random_scenarios(seed=SEED, count=N_SCEN):
    rng = random.Random(seed)

    def event():
        kind = rng.choice(["fault", "repair", "relay_drop", "relay_reset", "press", "jog", "wait", "until",
                           "startup"])
        if kind in ("fault", "repair"):
            return [kind, rng.choice(FAULTS)]
        if kind == "relay_reset":
            return [kind, rng.choice([0.05, 0.2, 1.0, 4.0])]
        if kind == "press":
            return [kind, rng.choice(list(BUTTONS))]
        if kind == "jog":
            return [kind, rng.choice(["pos", "neg"]), round(rng.uniform(0.05, 8), 2), rng.random() < 0.8]
        if kind == "wait":
            return [kind, rng.choice([0.01, 0.1, 0.3, 0.5, 1.0, 2.0, 5.0, 10.0, 20.0])]
        if kind == "until":
            return [kind, rng.choice(UNTIL)]
        return [kind]

    return [[["startup"]] + [event() for _ in range(rng.randint(1, MAX_EVENTS - 1))] for _ in range(count)]


def systematic_scenarios():
    """Half: one disturbance at a phase boundary. Half: two faults, the second at a boundary of the first."""
    up = [["startup"]]
    disturb = [[["fault", f]] for f in FAULTS] + [[["relay_drop"]], [["press", "stop"]]]
    phases = ["axis_moving", "inspect", "pick", "place", "move_b"]
    delays = [0.01, 0.3, 0.5, 1.0, 2.0]
    singles = []
    for i in range(len(disturb)):     # every disturbance once, phases and delays taken in turn
        singles.append(up + [["until", phases[i % 5]], ["wait", delays[i % 5]]] + disturb[i] + [["wait", 12.0]])
    singles += [up + [["press", "stop"], ["until", "stopped"], ["press", "home"], ["until", "homing"],
                      ["wait", d]] + disturb[i] + [["wait", 25.0]]
                for i, d in ((0, 0.01), (5, 0.5))]
    seconds = ["xEStopPressed", "xGateOpen", "xJam", "xDriveDead", "xHomeSignalLost", "xRobotFault",
               "xVisionDead", "xBreakerTrip"]
    pairs = list(itertools.permutations(seconds, 2))
    step = len(pairs) / (N_SCEN - len(singles))
    doubles = []
    for i in range(N_SCEN - len(singles)):
        a, b = pairs[int(i * step)]
        gap = [0.01, 0.2, 0.5, 1.0, 5.0][i % 5]
        doubles.append(up + [["until", "axis_moving"], ["fault", a], ["wait", gap], ["fault", b], ["wait", 2.0],
                             ["repair", a], ["wait", 0.5], ["relay_reset", 0.2], ["press", "clear"],
                             ["wait", 1.0]])
    return singles + doubles


def prompt():
    code = "\n\n".join(f"===== plc/{p.name} =====\n{p.read_text(encoding='utf-8')}"
                       for p in sorted((ROOT / "plc").glob("*.st")))
    return f"""You are testing the PLC code of a small robot cell on a simulator. Read the code and propose exactly
{N_SCEN} test scenarios likely to expose control bugs, including subtle ones a future change could introduce.

{VOCAB}

After your events, the harness removes every fault and runs a fixed operator recovery. A scenario fails if: the motion
monitor latches; an E-stop, gate or breaker input is open for 0.5 s without the state being ABORTING or ABORTED; the
state is EXECUTE with an alarm for 0.5 s; 15 s pass in EXECUTE with no alarm and no new move or part; or the machine
cannot be recovered. A scenario that fails on correct code is thrown away and counted against you.

Reply with only a JSON array of {N_SCEN} scenarios (each an array of events), no other text.

{code}
"""


def ask_claude(text, work):
    empty = work / "empty"
    empty.mkdir(exist_ok=True)
    done = subprocess.run(["/mnt/c/Windows/System32/cmd.exe", "/c", r"%APPDATA%\npm\claude.cmd",
                           "-p", "--model", "sonnet", "--strict-mcp-config", "--tools", '""'],
                          input=text, capture_output=True, text=True, encoding="utf-8", cwd=empty, timeout=1200)
    if done.returncode:
        raise RuntimeError(done.stderr + done.stdout)
    return done.stdout


def parse_scenarios(answer):
    found = re.search(r"\[\s*\[.*\]", answer, re.S)
    try:
        return json.loads(found.group(0)) if found else []
    except json.JSONDecodeError:   # crash fix after the first start: the model sent one scenario per line
        return [json.loads(line.strip().rstrip(",")) for line in answer.splitlines() if line.startswith("[[")]


def model_scenarios(work, ask=ask_claude):
    saved = work / "model_answer.txt"
    if not saved.exists():
        saved.write_text(ask(prompt(), work), encoding="utf-8")
    return parse_scenarios(saved.read_text(encoding="utf-8"))[:N_SCEN]


# ---------- mutants ----------

def candidates(text):
    """Every single change of the statements (not declarations, not comments): (start, end, new, what)."""
    blank = lambda m: re.sub(r"[^\n]", " ", m.group(0))
    code = re.sub(r"\(\*.*?\*\)", blank, text, flags=re.S)
    code = re.sub(r"^VAR\w*\b.*?END_VAR", blank, code, flags=re.S | re.M)
    out = []

    def every(pattern, new, what):
        for m in re.finditer(pattern, code, re.M):
            value = new(m) if callable(new) else new
            out.append((m.start(), m.end(), value, what))

    every(r"\bAND\b", "OR", "AND->OR")
    every(r"\bOR\b", "AND", "OR->AND")
    every(r"\bNOT\b ?", "", "drop NOT")
    every(r"(?<![<>:=])>(?![=>])", ">=", ">->>=")
    every(r">=", ">", ">=->>")
    every(r"<(?![=>])", "<=", "<-><=")
    every(r"<=", "<", "<=-><")
    every(r"<>", "=", "<>->=")
    every(r"\bTRUE\b", "FALSE", "TRUE->FALSE")
    every(r"\bFALSE\b", "TRUE", "FALSE->TRUE")
    every(r"(?<![\w.])[A-Za-z][\w.\[\]]* := [^;:\n()]+;", "", "delete assignment")
    every(r"\bIF (.+?) THEN\b", lambda m: f"IF NOT ({m.group(1)}) THEN", "negate IF")
    every(r"(?<=rTime := )c\w+", lambda m: f"{m.group(0)} * 4.0", "timer x4")
    every(r"(?<=rTime := )c\w+", lambda m: f"{m.group(0)} * 0.25", "timer /4")
    for enum, names in (("E_State", ["STOPPED", "IDLE", "EXECUTE", "STOPPING", "ABORTING", "ABORTED"]),
                        ("E_Seq", ["MOVE_A", "INSPECT", "PICK", "PLACE", "MOVE_B"])):
        every(rf"{enum}\.({'|'.join(names)})\b(?!:)",
              lambda m: f"{enum}.{names[(names.index(m.group(1)) + 1) % len(names)]}", f"{enum} swapped")
    return out


def mutate(text, change):
    start, end, new, _ = change
    return text[:start] + new + text[end:]


def make_copy(folder, control):
    """A temporary copy of what the checks need, with this control.st."""
    for name in ("drill", "plc", "ladder"):
        shutil.copytree(ROOT / name, folder / name, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("__pycache__"))
    for name in ("alarms.json", "build.sh"):
        shutil.copy(ROOT / name, folder / name)
    (folder / "plc/control.st").write_text(control, encoding="utf-8")


def checks_env(folder):
    """The tests look for the build in $HOME, so give them a home of their own."""
    tools = folder / "home/faultcell-tools"
    tools.mkdir(parents=True, exist_ok=True)
    shutil.copy(folder / "cell.so", tools / "cell.so")
    env = dict(os.environ, HOME=str(folder / "home"), FAULTCELL_TOOLS=str(drill.TOOLS),
               RUSTY_DIR=str(drill.TOOLS / "rusty"), LD_LIBRARY_PATH=str(drill.STD),
               PYTHONDONTWRITEBYTECODE="1")
    env.setdefault("PYTHONUSERBASE", str(Path.home() / ".local"))
    return env


def build(folder):
    env = dict(os.environ, RUSTY_DIR=str(drill.TOOLS / "rusty"))
    done = subprocess.run(["bash", str(folder / "build.sh"), str(folder / "plc"), str(folder / "cell.so")],
                          capture_output=True, text=True, env=env, timeout=300)
    return done.returncode == 0


def quick_checks(folder):
    """'' if the existing quick checks pass, else which one caught it."""
    env = checks_env(folder)
    for what, command in (("drill --quick", [sys.executable, "drill.py", "--quick", "--so", str(folder / "cell.so")]),
                          ("tests", [sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider",
                                     "-k", "not old_jog_bug", *QUICK_TESTS])):
        try:
            done = subprocess.run(command, cwd=folder / "drill", capture_output=True, text=True, env=env,
                                  timeout=600)
        except subprocess.TimeoutExpired:
            return f"{what}: timeout"
        if done.returncode:
            return f"{what}: {done.stdout[-600:]}"
    return ""


def make_mutants(work):
    saved = work / "mutants.json"
    if saved.exists():
        return json.loads(saved.read_text())
    original = (ROOT / "plc/control.st").read_text(encoding="utf-8")
    order = candidates(original)
    random.Random(SEED).shuffle(order)
    built, failed = [], 0
    with ThreadPoolExecutor(6) as pool:
        def one(item):
            index, change = item
            folder = work / f"m{index}"
            make_copy(folder, mutate(original, change))
            line = original.count("\n", 0, change[0]) + 1
            return (index, f"line {line}: {change[3]}", folder) if build(folder) else None

        todo = iter(enumerate(order))
        while len(built) < N_MUTANTS:
            batch = list(itertools.islice(todo, N_MUTANTS - len(built)))
            if not batch:
                break
            for result in pool.map(one, batch):
                if result:
                    built.append(result)
                else:
                    failed += 1
    print(f"{len(order)} candidate changes, {len(built)} compiled mutants, {failed} did not compile", flush=True)
    with ThreadPoolExecutor(3) as pool:
        caught = list(pool.map(lambda m: quick_checks(m[2]), built))
    out = {"candidates": len(order), "mutants": [
        {"name": name, "so": str(folder / "cell.so"), "caught_by": why}
        for (_, name, folder), why in zip(built, caught)]}
    saved.write_text(json.dumps(out, indent=1))
    return out


# ---------- experiment ----------

def verdict(caught, false_alarms):
    return all(caught["A"] >= caught[m] + 3 and false_alarms["A"] <= false_alarms[m] for m in "BC")


def experiment(work):
    good = work / "good"
    make_copy(good, (ROOT / "plc/control.st").read_text(encoding="utf-8"))
    if not build(good):
        raise RuntimeError("the original code does not build")
    why = quick_checks(good)
    if why:
        raise RuntimeError(f"the original code fails the quick checks, so nothing means anything: {why}")

    methods = {"A": model_scenarios(work), "B": random_scenarios(), "C": systematic_scenarios()}
    good_scen, false_alarms, info = {}, {}, {}
    for m, scenarios in methods.items():
        usable = [s for s in scenarios if valid(s)]
        why = play_all(good / "cell.so", usable)
        good_scen[m] = [s for s, w in zip(usable, why) if not w]
        false_alarms[m] = sum(bool(w) for w in why)
        info[m] = {"proposed": len(scenarios), "bad_vocabulary": len(scenarios) - len(usable),
                   "false_alarms": false_alarms[m], "used": len(good_scen[m]),
                   "failures_on_original": [{"why": w, "events": s} for s, w in zip(usable, why) if w]}
        print(m, {k: v for k, v in info[m].items() if k != "failures_on_original"}, flush=True)

    mutants = make_mutants(work)
    survivors = [m for m in mutants["mutants"] if not m["caught_by"]]
    picked = survivors if len(survivors) <= N_PICK else random.Random(SEED).sample(survivors, N_PICK)
    print(f"{len(survivors)} survivors, {len(picked)} used", flush=True)
    for mutant in picked:
        mutant["result"] = {m: next((w for w in play_all(mutant["so"], good_scen[m]) if w), "") for m in methods}
        print(mutant["name"], mutant["result"], flush=True)
    caught = {m: sum(bool(x["result"][m]) for x in picked) for m in methods}
    out = {"mutants": len(mutants["mutants"]), "survivors": len(survivors), "used": len(picked), "caught": caught,
           "methods": info, "picked": picked, "pass": verdict(caught, false_alarms)}
    (work / "results.json").write_text(json.dumps(out, indent=1))
    print("caught", caught, "false alarms", false_alarms, "PASS" if out["pass"] else "FAIL")
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    args = parser.parse_args()
    args.work.mkdir(parents=True, exist_ok=True)
    experiment(args.work.resolve())
