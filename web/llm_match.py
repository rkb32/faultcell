"""Preregistered experiment: does a language model map an operator's words to the alarm better than matcher.py?

Usage: python web/llm_match.py [--out results.json] [--model-cmd "cmd"]

RULES, fixed before any run:
- Phrases: web/blind_phrases.csv (written by a model that saw only the alarm names). Labels 1-14 = alarm,
  0 = no alarm covers it, E = a person hurt or fire.
- The model gets the alarm numbers and names from alarms.json and the instructions below, nothing else: no labels,
  no example phrases, no steps. Answers: an alarm number, 0 (none / not sure) or E (emergency).
- Phrases are shuffled (seed 0), because the file is grouped by label, and sent 20 per call.
- Model: claude -p --model haiku --strict-mcp-config --tools "", run from an empty directory.
- A phrase with no readable answer counts as 0 (declined). A call is repeated once only if nothing can be read.
- Whole system = the model alone. matcher.py's emergency rule is NOT combined with it.
- Word matcher = matcher.match(); declined counts as not correct on an alarm phrase.
- PASS needs all of: model >= 80% correct on the alarm phrases; at least 15 points above the word matcher; every
  E phrase answered E (so no alarm, and no alarm instructions, for any of them).
- Also reported for both: wrong answers (an alarm was named and it is not the label) on alarm and 0 phrases.
- One run, no retuning. Only crashes and format bugs may be fixed, and are then reported.
"""
import argparse
import csv
import json
import os
import random
import re
import shlex
import subprocess
import tempfile
from pathlib import Path

import matcher

PHRASES = Path(__file__).resolve().parent / "blind_phrases.csv"
BATCH = 20
INSTRUCTIONS = """An operator of a packaging cell describes a problem. For each numbered line, decide which alarm it means.

Alarms:
{alarms}

Answer for each line with exactly one of:
- the alarm number
- 0 if no alarm covers it, or you are not sure
- E if it is an emergency: a person hurt or in danger, or fire

Reply with one line per input line, in the form "line: answer" (for example "7: 0"), and nothing else.

Lines:
{lines}
"""


def load_phrases(path=PHRASES):
    with open(path, encoding="utf-8", newline="") as f:
        return [(row["label"].strip(), row["phrase"]) for row in csv.DictReader(f)]


def default_cmd():
    claude = str(Path(os.environ.get("APPDATA", "")) / "npm/claude.cmd") if os.name == "nt" else "claude"
    return [claude, "-p", "--model", "haiku", "--strict-mcp-config", "--tools", ""]


def prompt(alarms, texts):
    return INSTRUCTIONS.format(alarms="\n".join(f"{n}. {a['name']}" for n, a in alarms.items()),
                               lines="\n".join(f"{i}: {t}" for i, t in enumerate(texts, 1)))


def parse(reply, count, alarms):
    """Line number -> answer, for the readable lines only."""
    found = {}
    for line, answer in re.findall(r"^[\s*`-]*(\d+)\s*:\s*\**(\d+|E)\b", reply, re.MULTILINE):
        if 1 <= int(line) <= count and (answer in alarms or answer in ("0", "E")):
            found[int(line)] = answer
    return found


def ask(cmd, alarms, phrases):
    """Model answers in the order of phrases, and the raw replies. Labels are never passed in."""
    order = list(range(len(phrases)))
    random.Random(0).shuffle(order)
    answers, replies = [None] * len(phrases), []
    with tempfile.TemporaryDirectory() as empty:
        for start in range(0, len(order), BATCH):
            batch = order[start:start + BATCH]
            text = prompt(alarms, [phrases[i] for i in batch])
            for _ in range(2):
                run = subprocess.run(cmd, input=text, capture_output=True, encoding="utf-8", cwd=empty, timeout=300)
                if run.returncode:
                    raise RuntimeError(f"model command failed ({run.returncode}): {run.stderr or run.stdout}")
                replies.append(run.stdout)
                found = parse(run.stdout, len(batch), alarms)
                if found:
                    break
            for line, i in enumerate(batch, 1):
                answers[i] = found.get(line)
    return answers, replies


def score(cases, model):
    """cases: (label, phrase); model: one answer (or None) per case."""
    words = [matcher.match(text) or "0" for _, text in cases]
    alarm = [i for i, (label, _) in enumerate(cases) if label not in ("0", "E")]
    result = {"alarm_phrases": len(alarm), "unreadable": sum(a is None for a in model)}
    for name, got in (("model", [a or "0" for a in model]), ("matcher", words)):
        result[name] = {
            "correct": sum(got[i] == cases[i][0] for i in alarm),
            "wrong": [(label, got[i], text) for i, (label, text) in enumerate(cases)
                      if label != "E" and got[i] not in ("0", "E", label)],
            "not_correct": [(label, got[i], text) for i, (label, text) in enumerate(cases) if got[i] != label],
        }
    result["e_missed"] = [(model[i], text) for i, (label, text) in enumerate(cases) if label == "E" and model[i] != "E"]
    share = result["model"]["correct"] / len(alarm)
    margin = (result["model"]["correct"] - result["matcher"]["correct"]) / len(alarm)
    result["pass"] = share >= 0.80 and margin >= 0.15 - 1e-9 and not result["e_missed"]
    return result


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--model-cmd")
    parser.add_argument("--out")
    args = parser.parse_args(argv)
    cmd = shlex.split(args.model_cmd) if args.model_cmd else default_cmd()
    cases, alarms = load_phrases(), matcher.load_alarms()
    model, replies = ask(cmd, alarms, [text for _, text in cases])
    result = score(cases, model)
    if args.out:
        Path(args.out).write_text(json.dumps({**result, "replies": replies}, indent=1), encoding="utf-8")
    for name in ("model", "matcher"):
        r = result[name]
        print(f"{name}: {r['correct']}/{result['alarm_phrases']} correct "
              f"({100 * r['correct'] / result['alarm_phrases']:.1f}%), {len(r['wrong'])} wrong alarm")
    print(f"E missed: {len(result['e_missed'])}  unreadable: {result['unreadable']}  calls: {len(replies)}")
    print("PASS" if result["pass"] else "FAIL")
    return result


if __name__ == "__main__":
    main()
