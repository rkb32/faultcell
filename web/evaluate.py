"""Scores the matcher on the paraphrase sets. Usage: python web/evaluate.py [--show-dev | --show-second]"""
import sys

import matcher
import paraphrases


def score(cases):
    wrong, declined, false_picks, alarms, others = [], [], [], 0, 0
    for expected, text in cases:
        got = matcher.match(text)
        if expected == 0:
            others += 1
            if got:
                false_picks.append((text, got))
        else:
            alarms += 1
            if got is None:
                declined.append((text, expected))
            elif got != str(expected):
                wrong.append((text, got))
    return {"alarms": alarms, "wrong": wrong, "declined": declined, "others": others, "false_picks": false_picks}


def main():
    for label, cases, flag in (("DEV (tuned on)", paraphrases.DEV, "--show-dev"),
                               ("SECOND (regression, not held out)", paraphrases.SECOND, "--show-second")):
        r = score(cases)
        picked = r["alarms"] - len(r["declined"])
        right = picked - len(r["wrong"])
        print(f"{label}: {r['alarms']} alarm lines: {right} right, {len(r['wrong'])} WRONG alarm, "
              f"{len(r['declined'])} declined. {r['others']} should-decline lines: "
              f"{len(r['false_picks'])} picked an alarm anyway.")
        if flag in sys.argv:
            for kind in ("wrong", "declined", "false_picks"):
                for item in r[kind]:
                    print(f"  {kind}: {item}")


if __name__ == "__main__":
    main()
