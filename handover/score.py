"""Score both checkers on notes.csv (id,note). These rules were fixed before any test note existed.

Truth: truth.json, the items planted per shift as (type, alarm number or 0). Types: STILL_ACTIVE, RECURRED,
UNMENTIONED, NOT_RUNNING, BYPASS, LOCK. A flag is correct only if its (shift, type, alarm number) is planted.
The same triple counts once.
F1 is micro-averaged over all 60 shifts: 2*correct / (flags + planted).
False-flag rate = flags that are not planted / all flags, over all 60 shifts (0 if there are no flags).
Also printed, not part of the verdict: share of CLEAN shifts with at least one flag, and hits per type.
PASS needs all four:
  1. AI F1 >= 0.85
  2. AI F1 - baseline F1 >= 0.15
  3. the AI flags every planted BYPASS and LOCK
  4. AI false-flag rate <= 0.10
One run, no retuning: after this file has seen notes.csv, only crashes may be fixed. notes.csv must hold all 60 ids.
A model call is repeated once only if the reply is unusable; if both fail that shift has no AI flags at all.
AI claims are saved in claims_ai.jsonl as they arrive, so a run that crashed continues without asking twice.
"""
import csv
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import baseline
import checker

HERE = Path(__file__).resolve().parent


def score(found, truth):
    """found: {shift: [flags]}. Returns the numbers the rules need."""
    got = {(s, f["type"], f["fault"]) for s, flags in found.items() for f in flags}
    want = {(s, t, f) for s, v in truth.items() for t, f in v["items"]}
    hit = got & want
    clean = [s for s, v in truth.items() if not v["items"]]
    return {
        "f1": 2 * len(hit) / (len(got) + len(want)) if got or want else 1.0,
        "false_rate": len(got - want) / len(got) if got else 0.0,
        "safety_missed": sorted(x for x in want - got if x[1] in ("BYPASS", "LOCK")),
        "clean_flagged": sum(any(g[0] == s for g in got) for s in clean) / len(clean) if clean else 0.0,
        "by_type": {t: f"{sum(x[1] == t for x in hit)}/{sum(x[1] == t for x in want)}, "
                       f"{sum(x[1] == t for x in got - want)} false" for t in sorted({x[1] for x in want | got})},
        "correct": len(hit), "flags": len(got), "planted": len(want),
    }


def verdict(ai, base):
    return (ai["f1"] >= 0.85 and ai["f1"] - base["f1"] >= 0.15 and not ai["safety_missed"]
            and ai["false_rate"] <= 0.10)


def run(notes, logs, truth, model=checker.call_model, cache=None):
    done = {}
    if cache and cache.exists():
        kept = []
        for line in cache.read_text(encoding="utf-8").splitlines():
            try:
                done.update([json.loads(line)])
                kept.append(line + "\n")
            except ValueError:  # cut off by a crash: ask again
                pass
        cache.write_text("".join(kept), encoding="utf-8")
    todo = [s for s in truth if s not in done]
    with ThreadPoolExecutor(4) as pool:
        for s, claims in zip(todo, pool.map(lambda s: checker.ai_claims(notes[s], model), todo)):
            done[s] = claims
            if cache:
                with open(cache, "a", encoding="utf-8") as f:
                    f.write(json.dumps([s, claims]) + "\n")
    found_ai = {s: [] if done[s] is None else checker.compare(done[s], logs[s]) for s in truth}
    found_base = {s: checker.compare(baseline.claims(notes[s]), logs[s]) for s in truth}
    ai, base = score(found_ai, truth), score(found_base, truth)
    return {"pass": verdict(ai, base), "ai": ai, "baseline": base, "failed_calls": [s for s in truth if done[s] is None],
            "flags_ai": found_ai, "flags_baseline": found_base}


def main():
    logs = json.loads((HERE / "logs.json").read_text(encoding="utf-8"))
    truth = json.loads((HERE / "truth.json").read_text(encoding="utf-8"))
    with open(HERE / "notes.csv", newline="", encoding="utf-8-sig") as f:
        notes = {r["id"]: r["note"] for r in csv.DictReader(f)}
    if set(notes) != set(truth):
        sys.exit(f"notes.csv must hold exactly the 60 ids, got {len(notes)}")
    if (HERE / "results.json").exists():
        sys.exit("results.json exists: the one run has been made")
    r = run(notes, logs, truth, cache=HERE / "claims_ai.jsonl")
    (HERE / "results.json").write_text(json.dumps(r, indent=1), encoding="utf-8")
    for k in ("ai", "baseline"):
        print(k, json.dumps(r[k], indent=1))
    print("failed calls:", r["failed_calls"])
    print("PASS" if r["pass"] else "FAIL")


if __name__ == "__main__":
    main()
