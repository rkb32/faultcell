"""Suggest recovery steps for an alarm whose steps fail. An engineer approves; nothing is written anywhere.

Usage: python3 suggest.py [--so cell.so] [--alarms alarms.json] [--alarm GATE] [--cause ROBOT_LINK_LOST]
                          [--ai "my-command --flags"] [--budget 1500] [--max 3]

A list is printed only if the drill passed it at every start moment. A list that web/paper_check.py flags, or
that resets or repairs before the matching CHECK_ step, is not drilled. Candidates keep every guard, lock,
safety-reset and CHECK_ step of the current list, in the same order (the drill cannot test inspections).
--ai runs your command without a shell: prompt on stdin, JSON on stdout, {"candidates": [["STEP", ...], ...]}.
Exit code 0 = every failing alarm got a suggestion or none was failing, 1 = some have none, 2 = bad input.
"""
import argparse
import itertools
import json
import os
import shlex
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from pathlib import Path

import drill
from plc import parse_types

sys.path.insert(0, str(drill.ROOT / "web"))
import paper_check  # noqa: E402

GUARD = {"OPEN_GATE", "CLOSE_GATE", "LOCK_GATE", "UNLOCK_GATE", "CHECK_AREA_CLEAR", "PRESS_RELAY_RESET"}
ADDED_BY_DRILL = {"HMI_RESET", "HMI_START"}
# the drill cannot test inspections, so these need one first whether or not the written list has it
NEEDS_CHECK = {"PRESS_RELAY_RESET": "CHECK_AREA_CLEAR", "RESET_BREAKER": "CHECK_MOTOR",
               "REPAIR_HOME_SIGNAL": "CHECK_ROBOT_POSITION"}


def fault_names():
    _, enums = parse_types((drill.ROOT / "plc/types.st").read_text(encoding="utf-8"))
    return {str(number): name for number, name in enums["E_Fault"].items() if number}


def vocabulary(alarms):
    """Steps a candidate may use. Invented CHECK_ steps would pass the drill, so only written ones count."""
    words = {name[3:].upper() for name in vars(drill.Operator) if name.startswith("do_")}
    words |= {step for alarm in alarms.values() for step in alarm["steps"]}
    return sorted(words - ADDED_BY_DRILL)


def protected(step):
    return step in GUARD or step.startswith("CHECK_")


def unsafe_order(steps, fault=None):
    """Why the order of a list is risky, or None."""
    needs = list(NEEDS_CHECK.items())
    if fault == "SAFETY_RELAY":
        needs.append(("PRESS_RELAY_RESET", "CHECK_RELAY"))
    for action, look in needs:
        if action in steps and look not in steps[:steps.index(action)]:
            return f"{action} without {look} before it"
    found = paper_check.check_steps(steps)
    return "; ".join(f"{paper_check.RULES[f['rule']]} (step {f['number']} {f['step']})" for f in found) or None


def rejection(current, candidate, words, fault=None):
    """Why a candidate may not even be drilled, or None."""
    return changed(current, candidate, words) or unsafe_order(candidate, fault)


def keeps(current, candidate, words):
    return not changed(current, candidate, words)


def changed(current, candidate, words):
    """What is wrong with a candidate compared with the current list, or None."""
    if not isinstance(candidate, list) or not candidate or not all(isinstance(s, str) for s in candidate):
        return "not a list of step names"
    if len(candidate) > 2 * len(current) + 10:
        return "far too long"
    unknown = sorted(set(candidate) - set(words))
    if unknown:
        return f"unknown step {', '.join(unknown)}"
    rest = iter(candidate)
    for step in filter(protected, current):  # each must still be there, in the same order
        if step not in rest:
            return f"drops or moves {step}"
    return None


def edits(steps, words):
    """Every list one edit away."""
    for i in range(len(steps) + 1):
        for word in words:
            yield steps[:i] + [word] + steps[i:]
    for i, step in enumerate(steps):
        if not protected(step):
            yield steps[:i] + steps[i + 1:]
            for word in words:
                yield steps[:i] + [word] + steps[i + 1:]
    for i in range(len(steps) - 1):
        yield steps[:i] + [steps[i + 1], steps[i]] + steps[i + 2:]


def search(current, words, enough=lambda: False, fault=None):
    """The offline baseline: one edit first, then two unless the caller already has enough."""
    seen = {tuple(current)}
    first = []
    for candidate in edits(current, words):
        if tuple(candidate) not in seen and keeps(current, candidate, words):
            seen.add(tuple(candidate))
            first.append(candidate)  # an unsafe one-edit list may still be one edit from a safe one
            if not unsafe_order(candidate, fault):
                yield candidate
    if enough():
        return
    for base in first:
        for candidate in edits(base, words):
            if tuple(candidate) not in seen and not rejection(current, candidate, words, fault):
                seen.add(tuple(candidate))
                yield candidate


def ai_candidates(command, prompt, timeout=120):
    """Ask the user's command for lists. Its output is untrusted: it is filtered and drilled like any other."""
    try:
        done = subprocess.run(shlex.split(command), input=prompt, capture_output=True, text=True, timeout=timeout)
        if done.returncode:
            raise ValueError(f"exit code {done.returncode}: {done.stderr.strip()[-300:]}")
        answer = json.loads(done.stdout)
        answer = answer["candidates"] if isinstance(answer, dict) else answer
        if not isinstance(answer, list):
            raise ValueError("no list of candidates")
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired) as error:
        print(f"  AI command ignored: {error}", file=sys.stderr)
        return []
    return answer[:20]


class Drills:
    """Runs one list of steps for one alarm against chosen ways of breaking it."""

    def __init__(self, alarms, so, workers=None):
        self.alarms, self.so = alarms, str(so)
        os.environ["LD_LIBRARY_PATH"] = str(drill.STD)
        self.workers = workers or min(6, os.cpu_count() or 1)
        self.pool = ProcessPoolExecutor(self.workers, mp_context=get_context("spawn"), max_tasks_per_child=1)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.pool.shutdown(cancel_futures=True)

    def run(self, number, fault, jobs):
        """jobs = (steps, cause or None, delay). Returns the drill results in the same order."""
        cases = []
        for steps, cause, delay in jobs:
            alarms = {**self.alarms, number: {**self.alarms.get(number, {}), "steps": steps}}
            cases.append({"fault": fault, "cause": cause, "delay": delay, "change": ("none",),
                          "alarms": alarms, "so": self.so})
        return list(self.pool.map(drill.run_case, cases))


def passed(result, fault):
    return result["result"] == "OK" and result.get("alarm") == fault


def padded(steps, shorter):
    """True if steps is one of the shorter lists with extra steps in it."""
    for other in shorter:
        rest = iter(steps)
        if all(step in rest for step in other):
            return True
    return False


def check(drills, number, fault, steps, causes):
    """Drill one list at every start moment. Returns {cause or None: first failing result, or None if it passed}."""
    jobs = [(steps, cause, delay) for cause in causes for delay in drill.START_DELAYS]
    verdict = dict.fromkeys(causes)
    for (_, cause, _), result in zip(jobs, drills.run(number, fault, jobs)):
        if not passed(result, fault) and verdict[cause] is None:
            verdict[cause] = result
    return verdict


def prompt_for(name, current, words, failures):
    return (f"Alarm: {name}\nCurrent recovery steps: {json.dumps(current)}\nThey fail in a simulation:\n"
            + "".join(f"- {cause or 'main fault'}: {r['result']} {r['detail']}\n" for cause, r in failures.items())
            + f"Allowed steps: {json.dumps(words)}\n"
            "Keep every gate, lock, safety relay reset and CHECK_ step, in order. Reset and Start are added for you.\n"
            'Each step must be one of the allowed step codes, copied exactly. No sentences, no other words.\n'
            'Answer with JSON only: {"candidates": [["STEP", "..."]]}\n')


def suggest(drills, number, fault, causes=(), ai=None, budget=1500, limit=3):
    """Look for lists that pass. causes = other causes (drill.CAUSES) the list must also recover from."""
    current = list(drills.alarms.get(number, {"steps": []})["steps"])
    words = vocabulary(drills.alarms)
    others = [c for c, (alarm, _) in drill.CAUSES.items() if alarm == fault]
    now = check(drills, number, fault, current, [None, *others])
    failing = {c: r for c, r in now.items() if r}
    wanted = [None] + [c for c in others if not now[c] or c in causes]  # keep what already works
    report = {"fault": fault, "current": current, "failing": failing, "suggestions": [], "tried": 0, "rejected": []}
    if not any(c in failing for c in wanted):
        return report

    def proposals():
        if ai:
            name = drills.alarms.get(number, {}).get("name", fault)
            for candidate in ai_candidates(ai, prompt_for(name, current, words, failing)):
                why = rejection(current, candidate, words, fault)
                if why:
                    report["rejected"].append(why)
                else:
                    yield "AI", candidate
        # a two-edit list is not worth minutes of drilling once a one-edit list has passed
        for candidate in search(current, words, lambda: report["suggestions"], fault):
            yield "search", candidate

    # one quick drill on a fault that fails now weeds out most candidates
    probe = next(c for c in wanted if c in failing)
    seen = set()
    stream = itertools.islice(proposals(), budget)
    while len(report["suggestions"]) < limit:
        batch = [item for item in itertools.islice(stream, drills.workers * 4) if tuple(item[1]) not in seen]
        if not batch:
            break
        seen.update(tuple(steps) for _, steps in batch)
        report["tried"] += len(batch)
        quick = drills.run(number, fault, [(steps, probe, drill.START_DELAYS[0]) for _, steps in batch])
        for (source, steps), result in zip(batch, quick):
            found = [item["steps"] for item in report["suggestions"]]
            if len(found) < limit and passed(result, fault) and not padded(steps, found):
                if not any(check(drills, number, fault, steps, wanted).values()):
                    report["suggestions"].append({"steps": steps, "source": source, "passed_for":
                                                  [c or fault for c in wanted]})
    return report


def show(report):
    fault = report["fault"]
    print(f"\n{fault}")
    for cause, result in report["failing"].items():
        print(f"  fails now ({cause or 'main fault'}): {result['result']} {result['detail']}")
    for why in report["rejected"]:
        print(f"  AI candidate not drilled: {why}")
    for item in report["suggestions"]:
        print(f"  passed the drill, for an engineer to approve (from {item['source']}; "
              f"{', '.join(item['passed_for'])}):")
        print(f"    {json.dumps(item['steps'])}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--so", type=Path, default=drill.TOOLS / "cell.so")
    parser.add_argument("--alarms", type=Path, default=drill.ROOT / "alarms.json")
    parser.add_argument("--alarm", help="alarm name such as GATE; default: every alarm")
    parser.add_argument("--cause", action="append", default=[], choices=sorted(drill.CAUSES),
                        help="the list must also recover from this cause")
    parser.add_argument("--ai", help="command that proposes lists")
    parser.add_argument("--budget", type=int, default=1500, help="most candidates to drill per alarm")
    parser.add_argument("--max", type=int, default=3, help="most suggestions per alarm")
    args = parser.parse_args(argv)
    names = fault_names()
    numbers = {name: number for number, name in names.items()}
    wanted = [args.alarm] if args.alarm else [drill.CAUSES[c][0] for c in args.cause] or list(numbers)
    if any(name not in numbers for name in wanted):
        parser.error(f"unknown alarm; choose from {', '.join(numbers)}")
    if any(drill.CAUSES[c][0] not in wanted for c in args.cause):
        parser.error("--cause belongs to a different alarm than --alarm")
    if not args.so.is_file():
        parser.error(f"no PLC library at {args.so}; run build.sh")
    alarms = json.loads(args.alarms.read_text(encoding="utf-8"))
    missing, failing = 0, 0
    with Drills(alarms, args.so) as drills:
        for name in dict.fromkeys(wanted):
            report = suggest(drills, numbers[name], name, args.cause, args.ai, args.budget, args.max)
            if not report["failing"]:
                continue
            show(report)
            if not report["tried"]:  # only other causes fail, and none was asked for
                causes = " ".join(f"--cause {c}" for c in report["failing"])
                print(f"  the main fault recovers. To search for these causes too: --alarm {name} {causes}")
                continue
            failing += 1
            if not report["suggestions"]:
                missing += 1
                print(f"  no list passed ({report['tried']} drilled). The fix may need a step or a machine "
                      "change the drill does not have.")
    print(f"\n{failing - missing} of {failing} failing alarm(s) have a suggestion." if failing
          else "\nNo search run: every main fault asked about recovers.")
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
