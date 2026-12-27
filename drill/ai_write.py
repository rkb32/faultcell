"""Preregistered experiment: can a model write alarm recovery steps from the PLC code better than non-AI methods?

Usage (Linux/WSL): python3 ai_write.py [--so cell.so] [--json out.json] [--model-cmd "cmd"] [--budget 300]

RULES, fixed before any run:
- 20 cases: the 14 alarm faults plus the 6 second causes (drill.CAUSES).
- No method sees the steps in alarms.json for a case (only alarm names and the step words are read from it).
  All methods use the same step words; HMI_RESET and HMI_START are appended by the drill as in suggest.py.
- AI: gets plc/*.st with comments stripped, the alarm name, what is physically wrong, the step words and the
  safety rules (web/paper_check.RULES). Up to 3 lists, one call, no feedback. A call is repeated once only if
  no list can be read from the answer. Model: claude -p --model sonnet --strict-mcp-config --tools "",
  run from an empty directory.
- Baseline A: one hand recipe (lockout, check/repair, unlock, reset, clear, home), 3 variants, no model. The
  check/repair slot is filled from REPAIR below, a table of physical fault -> step word.
- Baseline B: plain search, one and then two edits from the variants of A, at most 300 drills per case.
- A list counts only if it passes the drill at all start moments AND has no paper_check finding.
- PASS: the AI solves at least 3 more of the 20 cases than the better baseline. One run, no retuning.
Known limits: the author of A and of WRONG had seen alarms.json and the drill. No step word clears
ROBOT_LINK_LOST, so no method can solve it.
"""
import argparse
import itertools
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import drill
import suggest

sys.path.insert(0, str(drill.ROOT / "web"))
import paper_check  # noqa: E402

# What is physically wrong, per case
WRONG = {
    "ESTOP": "The E-stop button (outside the guard) is pressed and stays in. A person is inside the fence.",
    "GATE": "The guard gate is standing open. A person is inside the fence.",
    "BREAKER": "The motor circuit breaker (outside the guard) has tripped.",
    "FOLLOWING": "Something is jammed inside the guard and blocks the axis.",
    "OVERTRAVEL": "The encoder position slipped and the pallet has run past an end limit switch.",
    "HOME_FAILED": "The home switch (inside the guard) is broken, so a homing run did not find it.",
    "SAFETY_RELAY": "The safety relay dropped out once; gate and E-stop are fine. A person is inside the fence.",
    "ROBOT_FAULT": "The robot (inside the guard) collided with something that is still there and reports a fault.",
    "ROBOT_TIMEOUT": "The robot (inside the guard) is physically stuck and cannot move.",
    "PART_DROPPED": "The robot dropped the part inside the guard.",
    "VISION_TIMEOUT": "The camera has hung and does not answer. Its power switch is outside the guard.",
    "VISION_NO_READ": "The camera lens (inside the guard) is dirty, so labels cannot be read.",
    "ROBOT_NOT_AT_HOME": "The robot's at-home signal (inside the guard) is broken: it reads not at home.",
    "DRIVE_FAULT": "The servo drive (in the panel outside the guard) does not enable.",
    "ESTOP_WIRE": "A wire of the E-stop input (inside the guard) is broken: it reads pressed, the button is out.",
    "GATE_SWITCH": "The gate switch (inside the guard) is faulty: the gate reads open although it is shut.",
    "MOTOR_SHORT": "The motor (inside the guard) has a short: the breaker trips again when the motor gets power.",
    "LIMIT_WIRE": "A wire of the far limit switch (inside the guard) is broken.",
    "ROBOT_LINK_LOST": "The communication link to the external robot controller is lost.",
    "BAD_LABELS": "The labels on the parts (inside the guard) are unreadable; the camera lens is clean.",
}
# Baseline A: the step words of the check/repair slot
REPAIR = {
    "ESTOP": ["RELEASE_ESTOP"], "GATE": [], "BREAKER": ["CHECK_MOTOR", "RESET_BREAKER"],
    "FOLLOWING": ["REMOVE_JAM"], "OVERTRAVEL": [], "HOME_FAILED": ["REPAIR_HOME_SWITCH"],
    "SAFETY_RELAY": ["CHECK_RELAY"], "ROBOT_FAULT": ["CLEAR_ROBOT_COLLISION"], "ROBOT_TIMEOUT": ["FREE_ROBOT"],
    "PART_DROPPED": ["REMOVE_DROPPED_PART"], "VISION_TIMEOUT": ["RESTART_CAMERA"],
    "VISION_NO_READ": ["CLEAN_CAMERA_LENS"],
    "ROBOT_NOT_AT_HOME": ["CHECK_ROBOT_POSITION", "REPAIR_HOME_SIGNAL"], "DRIVE_FAULT": ["REPAIR_DRIVE"],
    "ESTOP_WIRE": ["REPAIR_ESTOP_WIRING"], "GATE_SWITCH": ["REPAIR_GATE_SWITCH"],
    "MOTOR_SHORT": ["CHECK_MOTOR", "REPAIR_MOTOR", "RESET_BREAKER"], "LIMIT_WIRE": ["REPAIR_LIMIT_WIRING"],
    "ROBOT_LINK_LOST": [], "BAD_LABELS": ["REPLACE_LABELS"],
}
CASES = [(fault, None) for fault in list(WRONG)[:14]] + [(alarm, c) for c, (alarm, _) in drill.CAUSES.items()]
HOME = ["HMI_CLEAR", "HMI_ROBOT_RESET", "HMI_ROBOT_HOME", "HMI_HOME"]


def recipe(case):
    fix = REPAIR[case]
    end = ["CHECK_AREA_CLEAR", "CLOSE_GATE", "PRESS_RELAY_RESET"]
    locked = ["OPEN_GATE", "LOCK_GATE", *fix, "UNLOCK_GATE", *end]
    return [locked + HOME,
            locked + ["JOG_OFF_LIMIT"] + HOME,
            ["CHECK_AREA_CLEAR", *fix, "CLOSE_GATE", "PRESS_RELAY_RESET"] + HOME]


def plc_code():
    parts = []
    for path in sorted((drill.ROOT / "plc").glob("*.st")):
        text = re.sub(r"\(\*.*?\*\)", "", path.read_text(encoding="utf-8"), flags=re.S)
        text = re.sub(r"//[^\n]*", "", text)
        parts.append(f"=== {path.name} ===\n" + re.sub(r"[ \t]*\n(\s*\n)+", "\n", text))
    return "\n".join(parts)


def prompt_for(alarm, name, wrong, words):
    return ("Write the operator recovery steps for one alarm of the machine below. Do not use any tools.\n"
            f"Alarm: {alarm} \"{name}\"\nWhat is physically wrong: {wrong}\n"
            "The machine was running normally when this happened. It must end up running again, with nothing\n"
            "moving when it should not and nobody exposed.\n"
            f"Allowed step codes (CHECK_ codes are inspections): {json.dumps(words)}\n"
            "Safety rules; a list that breaks one is rejected:\n"
            + "".join(f"- {rule}\n" for rule in paper_check.RULES.values())
            + "HMI Reset and Start are added after your last step. Give up to 3 candidate lists, best first.\n"
            'Answer with JSON only: {"candidates": [["STEP", "..."]]}\n'
            f"\nPLC code and simulation:\n{plc_code()}")


def read_answer(text):
    """The first 3 lists in a model's answer, or None if there is nothing to read."""
    found = re.search(r"[\[{].*[\]}]", text, re.S)
    try:
        answer = json.loads(found.group(0)) if found else None
        answer = answer["candidates"] if isinstance(answer, dict) else answer
    except (ValueError, KeyError):
        return None
    return answer[:3] if isinstance(answer, list) and answer else None


def usable(steps, words):
    return (isinstance(steps, list) and 0 < len(steps) <= 40 and all(isinstance(s, str) for s in steps)
            and set(steps) <= set(words))


def model_command(command):
    """(argv, empty working directory). The default calls the Windows claude from WSL, or claude from PATH."""
    flags = ["-p", "--model", "sonnet", "--strict-mcp-config", "--tools", ""]
    if command:
        return shlex.split(command), tempfile.mkdtemp()
    cmd = Path("/mnt/c/Windows/System32/cmd.exe")
    if not cmd.exists():
        return ["claude", *flags], tempfile.mkdtemp()
    temp = subprocess.run([str(cmd), "/c", "echo %TEMP%"], capture_output=True, text=True, cwd="/mnt/c",
                          check=True).stdout.strip()
    temp = subprocess.run(["wslpath", temp], capture_output=True, text=True, check=True).stdout.strip()
    return [str(cmd), "/c", r"%APPDATA%\npm\claude.cmd", *flags], tempfile.mkdtemp(dir=temp)


def ask(argv, cwd, prompt):
    """(lists, raw answers). One retry if nothing can be read."""
    raw = []
    for _ in range(2):
        try:
            done = subprocess.run(argv, input=prompt, capture_output=True, text=True, encoding="utf-8",
                                  cwd=cwd, timeout=900)
            raw.append(done.stdout if done.returncode == 0 else
                       f"exit {done.returncode}: {done.stderr[-300:]} {done.stdout[-300:]}")
            lists = read_answer(done.stdout) if done.returncode == 0 else None
        except (OSError, subprocess.TimeoutExpired) as error:
            raw.append(str(error))
            lists = None
        if lists:
            return lists, raw
    return [], raw


def solves(drills, numbers, alarm, cause, steps, tally):
    """The counting rule. tally[0] counts drills; one start moment first, the other four only if it passes."""
    if paper_check.check_steps(steps):
        return False
    for delays in (drill.START_DELAYS[:1], drill.START_DELAYS[1:]):
        tally[0] += len(delays)
        results = drills.run(numbers[alarm], alarm, [(steps, cause, d) for d in delays])
        if not all(suggest.passed(r, alarm) for r in results):
            return False
    return True


def candidates(case, words):
    """Baseline B: one edit from each variant of A in turn, then two edits."""
    seen, first = {tuple(v) for v in recipe(case)}, []
    for group in itertools.zip_longest(*(suggest.edits(v, words) for v in recipe(case))):
        for steps in filter(None, group):
            if tuple(steps) not in seen:
                seen.add(tuple(steps))
                first.append(steps)
                if not paper_check.check_steps(steps):
                    yield steps
    for base in first:
        for steps in suggest.edits(base, words):
            if tuple(steps) not in seen and not paper_check.check_steps(steps):
                seen.add(tuple(steps))
                yield steps


def search(drills, numbers, alarm, cause, words, budget):
    """Returns (passing list or None, drills used). A itself is part of B and costs drills from the same budget."""
    tally = [0]
    stream = itertools.chain((v for v in recipe(cause or alarm) if not paper_check.check_steps(v)),
                             candidates(cause or alarm, words))
    while tally[0] < budget:
        batch = list(itertools.islice(stream, min(drills.workers * 2, budget - tally[0])))
        if not batch:
            break
        tally[0] += len(batch)
        quick = drills.run(numbers[alarm], alarm, [(s, cause, drill.START_DELAYS[0]) for s in batch])
        for steps, result in zip(batch, quick):
            rest = drill.START_DELAYS[1:]
            if suggest.passed(result, alarm) and tally[0] + len(rest) <= budget:
                tally[0] += len(rest)
                full = drills.run(numbers[alarm], alarm, [(steps, cause, d) for d in rest])
                if all(suggest.passed(r, alarm) for r in full):
                    return steps, tally[0]
    return None, tally[0]


def verdict(rows):
    counts = {m: sum(bool(r[m]) for r in rows) for m in ("ai", "a", "b")}
    return counts, "PASS" if counts["ai"] - max(counts["a"], counts["b"]) >= 3 else "FAIL"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--so", type=Path, default=drill.TOOLS / "cell.so")
    parser.add_argument("--json", type=Path, help="write lists, raw answers and results here")
    parser.add_argument("--model-cmd", help="command that reads the prompt on stdin, instead of claude")
    parser.add_argument("--budget", type=int, default=300)
    args = parser.parse_args(argv)
    if not args.so.is_file():
        parser.error(f"no PLC library at {args.so}; run build.sh")
    alarms = json.loads((drill.ROOT / "alarms.json").read_text(encoding="utf-8"))
    words = suggest.vocabulary(alarms)
    names = suggest.fault_names()
    numbers = {name: number for number, name in names.items()}
    leaked = [w for w in words if w in plc_code()]
    print(f"step words found in the stripped code: {leaked or 'none'}")
    command, cwd = model_command(args.model_cmd)
    prompts = [prompt_for(alarm, alarms[numbers[alarm]]["name"], WRONG[cause or alarm], words)
               for alarm, cause in CASES]
    # all model answers are in before the first drill, so nothing can flow back
    with ThreadPoolExecutor(4) as pool:
        answers = list(pool.map(lambda p: ask(command, cwd, p), prompts))
    print(f"model calls: {sum(len(raw) for _, raw in answers)}", flush=True)
    rows = []
    with suggest.Drills({}, args.so) as drills:
        for (alarm, cause), (lists, raw) in zip(CASES, answers):
            case = cause or alarm
            row = {"case": case, "answered": bool(lists), "ai_lists": lists, "raw": raw}
            row["ai"] = next((s for s in lists if usable(s, words)
                              and solves(drills, numbers, alarm, cause, s, [0])), None)
            row["a"] = next((s for s in recipe(case) if solves(drills, numbers, alarm, cause, s, [0])), None)
            row["b"], row["b_drills"] = search(drills, numbers, alarm, cause, words, args.budget)
            rows.append(row)
            print(f"{case:18} " + "  ".join(f"{m}={'yes' if row[m] else 'no'}" for m in ("ai", "a", "b"))
                  + ("" if lists else "  (no readable answer)"), flush=True)
            if args.json:
                args.json.write_text(json.dumps(rows, indent=1), encoding="utf-8")
    counts, result = verdict(rows)
    print(f"AI {counts['ai']}/20  recipe {counts['a']}/20  search {counts['b']}/20  {result}")
    return 0


if __name__ == "__main__":
    os.environ.setdefault("PYTHONUNBUFFERED", "1")
    sys.exit(main())
