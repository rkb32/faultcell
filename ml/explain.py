"""Preregistered experiment: can a model say "what is blocking this?" on unnamed PLC code better than a trace?

Usage (WSL): python3 ml/explain.py --workdir /mnt/c/.../empty-scratch [--dry-run] [--json out.json]

RULES, fixed before any run:
- Temp copy of plc/control.st with comments stripped and every identifier renamed to a meaningless id
  (one consistent mapping). Added for both methods, renamed the same way: plc/types.st (the constants and
  enum values the code needs) and the ladder block FB_Interlocks as ST (FB_Cell calls it).
- 40 questions, seed 2027. One call of the cell block from a stated start: given stored variables (all others
  at declared initial values) and given input values. A target variable does not get the wanted value; which
  single boolean candidate input, if inverted, gives it? Irrelevant inputs are randomised.
- Ground truth: the compiled ORIGINAL, inverting each candidate and running it. A question is kept only if
  exactly one inversion works. At most 2 questions per (target, answer). Model and trace never decide truth.
  The obfuscated copy is compiled too and must behave the same.
- AI: claude -p --model sonnet --strict-mcp-config --tools "" from an empty directory, one question per call.
  A call is repeated once only if it returns nothing. No answer line = wrong.
- Baseline: explain_trace.py, same information, written before any result was seen. No execution of the code.
- PASS: AI >= 90% correct AND at least 15 points above the trace. One run, no retuning; only crashes fixed.
Known limits: one program; one-call questions, so timers never expire; the author of the trace had read the code.
"""
import argparse
import ctypes
import json
import os
import random
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "ml"))
sys.path.insert(0, str(ROOT / "drill"))
sys.path.insert(0, str(ROOT / "ladder"))
import explain_trace  # noqa: E402

SEED, QUESTIONS = 2027, 40
KEYWORDS = set("""FUNCTION_BLOCK END_FUNCTION_BLOCK PROGRAM END_PROGRAM VAR VAR_INPUT VAR_OUTPUT VAR_GLOBAL CONSTANT
END_VAR TYPE END_TYPE STRUCT END_STRUCT ARRAY OF IF THEN ELSIF ELSE END_IF CASE END_CASE FOR TO BY DO END_FOR
NOT AND OR XOR MOD TRUE FALSE BOOL DINT LREAL ABS SEL MIN MAX""".split())

CMDS = ["Hmi.xCmdClear", "Hmi.xCmdHome", "Hmi.xCmdReset", "Hmi.xCmdStart", "Hmi.xCmdStop", "Hmi.xCmdRobotReset",
        "Hmi.xCmdRobotHome", "Hmi.xJogPos", "Hmi.xJogNeg"]
INPUTS = ["Di." + f for f in ("xEStopOk", "xGateClosed", "xRelayOn", "xBreakerOk", "xLimitPosOk", "xLimitNegOk",
                              "xHomeSwitch")] + \
         ["AxisSts.xEnabled", "AxisSts.xInPos"] + \
         ["RobotSts." + f for f in ("xReady", "xRunning", "xFault", "xAtHome", "xDone", "xGripOk")] + \
         ["VisionSts." + f for f in ("xReady", "xBusy", "xDone")] + ["xMovePermit", "xRobotPermit"]
CANDIDATES = INPUTS + CMDS
NUMBERS = ["AxisSts.rPos", "AxisSts.rVel", "AxisSts.rFollowErr", "RobotSts.nProgramEcho"]
STORED = ["eState", "eSeq", "xHomed", "xRobotHomed", "xJogArmed"]
STATE = {"STOPPED": 2, "IDLE": 4, "EXECUTE": 6, "ABORTED": 9, "CLEARING": 1, "RESETTING": 15}
SEQ = {"MOVE_A": 0, "INSPECT": 1, "PICK": 2, "PLACE": 3}
HEALTHY = {k: True for k in ("Di.xEStopOk", "Di.xGateClosed", "Di.xRelayOn", "Di.xBreakerOk", "Di.xLimitPosOk",
                             "Di.xLimitNegOk", "AxisSts.xEnabled", "AxisSts.xInPos", "RobotSts.xReady",
                             "RobotSts.xAtHome", "RobotSts.xGripOk", "VisionSts.xReady", "xMovePermit",
                             "xRobotPermit")}


def scenario(state, target, wanted, seq="MOVE_A", on=(), **extra):
    values = {k: False for k in CANDIDATES}
    values.update(HEALTHY)
    values.update({k: True for k in on})
    values.update({"AxisSts.rPos": 100.0, "AxisSts.rVel": 0.0, "AxisSts.rFollowErr": 0.0,
                   "RobotSts.nProgramEcho": 0, "eState": STATE[state], "eSeq": SEQ[seq], "xHomed": True,
                   "xRobotHomed": True, "xJogArmed": True})
    values.update(extra)
    return values, target, wanted


def scenarios():
    far = {"AxisSts.rPos": 500.0}
    echo = "RobotSts.nProgramEcho"
    return [
        scenario("STOPPED", "Hmi.nState", STATE["IDLE"], on=["Hmi.xCmdReset"]),
        scenario("IDLE", "Hmi.nState", STATE["EXECUTE"], on=["Hmi.xCmdStart"]),
        scenario("IDLE", "Hmi.nState", STATE["IDLE"]),
        scenario("ABORTED", "Hmi.nState", STATE["STOPPED"], on=["Hmi.xCmdClear"]),
        scenario("STOPPED", "Hmi.xHoming", True, on=["Hmi.xCmdHome"]),
        scenario("STOPPED", "Hmi.xRobotHoming", True, on=["Hmi.xCmdRobotHome"]),
        scenario("STOPPED", "RobotCmd.xFaultReset", True, on=["Hmi.xCmdRobotReset"]),
        scenario("STOPPED", "RobotCmd.xEnable", True),
        scenario("EXECUTE", "AxisCmd.nMode", 1, **far),
        scenario("EXECUTE", "Hmi.nState", STATE["EXECUTE"], **far),
        scenario("EXECUTE", "AxisCmd.xEnable", True, **far),
        scenario("EXECUTE", "RobotCmd.nProgram", 1, "PICK"),
        scenario("EXECUTE", "RobotCmd.xStart", True, "PICK", **{echo: 1}),
        scenario("EXECUTE", "RobotCmd.xStart", True, "PLACE", **{echo: 3}),
        scenario("EXECUTE", "VisionCmd.xTrigger", True, "INSPECT"),
        scenario("STOPPED", "AxisCmd.nMode", 2, on=["Hmi.xJogPos"]),
        scenario("ABORTED", "AxisCmd.nMode", 2, on=["Hmi.xJogNeg"]),
    ]


# --- sources ---
def originals():
    import ladder
    rungs = subprocess.run([sys.executable, str(ROOT / "ladder/ladder.py"), "st", str(ROOT / "ladder/interlock.rungs")],
                           capture_output=True, text=True, check=True).stdout
    return [(ROOT / "plc/types.st").read_text(encoding="utf-8"), (ROOT / "plc/control.st").read_text(encoding="utf-8"),
            rungs]


def strip_comments(text):
    text = re.sub(r"\(\*.*?\*\)", " ", text, flags=re.S)
    text = re.sub(r"//[^\n]*|\{[^}]*\}", " ", text)
    return re.sub(r"[ \t]+\n", "\n", text)


def obfuscate(texts, seed=SEED):
    """Rename every identifier (case-insensitive, one mapping over all texts)."""
    texts = [strip_comments(t) for t in texts]
    word = re.compile(r"\b[A-Za-z_]\w*\b")
    names = sorted({w.lower() for t in texts for w in word.findall(t) if w.upper() not in KEYWORDS})
    numbers = random.Random(seed).sample(range(100, 1000), len(names))
    mapping = {n: f"v{k}" for n, k in zip(names, numbers)}
    out = [word.sub(lambda m: mapping.get(m.group(0).lower(), m.group(0)), t) for t in texts]
    return out, lambda path: ".".join(mapping[p.lower()] for p in path.split("."))


# --- ground truth ---
def probe_source(n):
    """An ST program that sets the start state of a fresh cell and calls it once. `n` renames identifiers."""
    stored = "".join(f"    gp_{s} : {'DINT' if s[0] == 'e' else 'BOOL'};\n" for s in STORED)
    sets = "".join(f"{n('c')}.{n(s)} := gp_{s};\n" for s in STORED)
    return f"""VAR_GLOBAL
{stored}    gp_move : BOOL;
    gp_robot : BOOL;
END_VAR
PROGRAM MAIN
VAR {n('c')}, {n('f')} : {n('FB_Cell')}; END_VAR
{n('c')} := {n('f')};
{sets}{n('c')}({n('xMovePermit')} := gp_move, {n('xRobotPermit')} := gp_robot);
END_PROGRAM
"""


def compile_probe(texts, n, work, tag):
    import drill
    src = work / tag
    src.mkdir()
    for i, text in enumerate(texts):
        (src / f"s{i}.st").write_text(text, encoding="utf-8")
    (src / "probe.st").write_text(probe_source(n), encoding="utf-8")
    t = Path(os.environ.get("RUSTY_DIR", drill.TOOLS / "rusty"))
    out = work / f"{tag}.so"
    done = subprocess.run([str(t / "plc"), "--shared", "--linker=cc", "-o", str(out), *map(str, src.glob("*.st")),
                           "-i", str(t / "std/usr/share/plc/include/*.st"),
                           "-L", str(t / "std/usr/lib/x86_64-linux-gnu"), "-l", "iec61131std"],
                          capture_output=True, text=True)
    if done.returncode:
        sys.exit(done.stdout + done.stderr)
    return out


class Probe:
    def __init__(self, so, n):
        import drill
        import plc
        ctypes.CDLL(str(drill.STD / "libiec61131std.so"), mode=ctypes.RTLD_GLOBAL)
        self.lib = ctypes.CDLL(str(so))
        layout, _ = plc.parse_types((ROOT / "plc/types.st").read_text(encoding="utf-8"))
        self.vars = {name: struct.in_dll(self.lib, n(name)) for name, struct in layout.items()}
        self.instance = ctypes.c_byte.in_dll(self.lib, "MAIN_instance")

    def run(self, values, target):
        for struct in self.vars.values():
            ctypes.memset(ctypes.addressof(struct), 0, ctypes.sizeof(struct))
        for key, value in values.items():
            if "." in key:
                group, field = key.split(".")
                setattr(self.vars[group], field, value)
        for s in STORED:
            kind = ctypes.c_int32 if s[0] == "e" else ctypes.c_bool
            kind.in_dll(self.lib, "gp_" + s).value = values[s]
        ctypes.c_bool.in_dll(self.lib, "gp_move").value = values["xMovePermit"]
        ctypes.c_bool.in_dll(self.lib, "gp_robot").value = values["xRobotPermit"]
        self.lib.MAIN(ctypes.byref(self.instance))
        group, field = target.split(".")
        return getattr(self.vars[group], field)


def make_questions(run, seed=SEED, count=QUESTIONS):
    """`run(values, target)` executes the original."""
    rng = random.Random(seed)
    base = scenarios()
    for values, target, wanted in base:
        assert run(values, target) == wanted, f"scenario does not reach {target}={wanted}: {values}"
    questions, used, seen = [], {}, set()
    for attempt in range(200000):
        if len(questions) == count:
            break
        values, target, wanted = base[attempt % len(base)]
        values = dict(values)
        for key in rng.sample(INPUTS, len(INPUTS)):
            if rng.random() < 0.35:
                values[key] = not values[key]
                if run(values, target) != wanted:
                    values[key] = not values[key]
        key = rng.choice(INPUTS)
        values[key] = not values[key]
        if run(values, target) == wanted:
            continue
        fixes = [c for c in CANDIDATES if run({**values, c: not values[c]}, target) == wanted]
        if len(fixes) != 1 or used.get((attempt % len(base), fixes[0]), 0) >= 2:
            continue
        mark = (attempt % len(base), tuple(sorted(values.items())))
        if mark in seen:
            continue
        seen.add(mark)
        used[attempt % len(base), fixes[0]] = used.get((attempt % len(base), fixes[0]), 0) + 1
        questions.append({"values": values, "target": target, "wanted": wanted, "answer": fixes[0],
                          "scenario": attempt % len(base)})
    assert len(questions) == count, f"only {len(questions)} questions"
    return questions


# --- the two methods ---
def renamed(question, n):
    """The question in obfuscated names. Keys are the names the code uses inside the cell block."""
    values = {}
    for key, value in question["values"].items():
        values[n(key)] = value
    return values, [n(c) for c in CANDIDATES], n(question["target"]), question["wanted"]


def show(value):
    return str(value).upper() if isinstance(value, bool) else str(value)


def prompt(code, question, n):
    values, candidates, target, wanted = renamed(question, n)
    stored = "\n".join(f"  {n(s)} = {show(values[n(s)])}" for s in STORED)
    others = [n(k) for k in INPUTS + CMDS + NUMBERS]
    inputs = "\n".join(f"  {k} = {show(values[k])}" for k in others)
    return f"""IEC 61131-3 structured text with meaningless identifiers:

{code}

One instance of function block {n('FB_Cell')} is called exactly once.
Before the call its stored variables are (all other internal variables have their declared initial values):
{stored}
All global structure fields not listed below are zero/FALSE. Its two VAR_INPUTs and the global fields are:
{inputs}

After this call {target} is NOT {show(wanted)}. It would be {show(wanted)} if exactly one of these boolean inputs
had the opposite value: {", ".join(candidates)}
Which one? Reason from the code, then end with exactly one line: ANSWER: <name as written above>
"""


def ask(text, workdir):
    done = None
    for _ in range(2):
        done = subprocess.run(["/mnt/c/Windows/System32/cmd.exe", "/c",
                               r"%APPDATA%\npm\claude.cmd", "-p", "--model", "sonnet",
                               "--strict-mcp-config", "--tools", ""], input=text, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", cwd=workdir, timeout=900)
        if done.returncode == 0 and done.stdout.strip():
            return done.stdout
    raise RuntimeError(f"model call failed: {done.stdout[-500:]} {done.stderr[-500:]}")


def read_answer(reply):
    found = re.findall(r"ANSWER:\W*?([A-Za-z_]\w*(?:\.\w+)*)", reply)
    return found[-1] if found else ""


def score(questions, code, n, model):
    program = explain_trace.Program(code, n("FB_Cell"))
    traced = []
    for q in questions:
        values, candidates, target, wanted = renamed(q, n)
        traced.append(explain_trace.trace(program, values, set(candidates), target, wanted) == n(q["answer"]))
    with ThreadPoolExecutor(5) as pool:
        replies = list(pool.map(lambda q: model(prompt(code, q, n)), questions))
    ai = [read_answer(r) == n(q["answer"]) for q, r in zip(questions, replies)]
    return ai, traced, replies


def verdict(ai, traced):
    a, t = 100 * sum(ai) / len(ai), 100 * sum(traced) / len(traced)
    return a, t, a >= 90 and a - t >= 15


def main():
    args = argparse.ArgumentParser()
    args.add_argument("--workdir", help="empty directory on the Windows drive for the model calls")
    args.add_argument("--dry-run", action="store_true", help="build questions and check nothing crashes; no scores")
    args.add_argument("--json")
    a = args.parse_args()
    work = Path(tempfile.mkdtemp())
    texts = originals()
    obf, n = obfuscate(texts)
    same = lambda path: path
    original = Probe(compile_probe(texts, same, work, "original"), same)
    hidden = Probe(compile_probe(obf, lambda p: p if p in ("c", "f") else n(p), work, "hidden"), n)

    def run(values, target):
        return original.run(values, target)

    questions = make_questions(run)
    for q in questions:  # the obfuscated copy behaves like the original
        for key in [None, q["answer"]]:
            values = dict(q["values"])
            if key:
                values[key] = not values[key]
            assert hidden.run(values, q["target"]) == original.run(values, q["target"])
    code = "\n".join(obf)
    if a.dry_run:
        score(questions, code, n, lambda text: "")
        print(f"{len(questions)} questions built, trace ran, prompt {len(prompt(code, questions[0], n))} chars")
        return
    ai, traced, replies = score(questions, code, n, lambda text: ask(text, a.workdir))
    ai_pct, trace_pct, passed = verdict(ai, traced)
    print(f"AI {sum(ai)}/{len(ai)} ({ai_pct:.1f}%)  trace {sum(traced)}/{len(traced)} ({trace_pct:.1f}%)  "
          f"{'PASS' if passed else 'FAIL'}")
    print(f"answer lines missing: {sum(not read_answer(r) for r in replies)}")
    if a.json:
        Path(a.json).write_text(json.dumps([{**q, "ai_ok": x, "trace_ok": y, "reply": r}
                                            for q, x, y, r in zip(questions, ai, traced, replies)], indent=1))


if __name__ == "__main__":
    main()
