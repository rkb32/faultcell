"""What did this change break? Compare the drill before and after.

Usage: python3 changes.py old.json new.json [--old-alarms a.json] [--new-alarms b.json]
       python3 changes.py --so cell.so --old-alarms a.json          (runs both drills, then compares)
       python3 changes.py --old-so old.so --new-so new.so           (both built from the current types.st)

The .json files come from `drill.py --json`. Give the alarms file each was made from if it is not alarms.json:
steps are compared by name, so editing a list does not shift the comparison.
A CHECK_, guard, lock or safety reset step removed from a list counts as broken: the drill may not notice.
Exit code 0 = nothing broke, 1 = something did, 2 = the inputs cannot be compared.
"""
import argparse
import json
import sys
from collections import Counter
from pathlib import Path

import drill
from plc import parse_types
from suggest import protected

HARM = ("UNSAFE", "EXPOSED")


def fault_numbers():
    _, enums = parse_types((drill.ROOT / "plc/types.st").read_text(encoding="utf-8"))
    return {name: str(number) for number, name in enums["E_Fault"].items()}


def by_name(results, alarms, numbers):
    """Key every drill by what it did (step names, not positions). Raises ValueError on a wrong alarms file."""
    keyed, omits = {}, Counter()
    for r in results:
        steps = alarms.get(numbers.get(r["fault"]), {"steps": []})["steps"]
        kind, *where = r["change"]
        if kind == "none":
            variant = ("none",)
        else:
            i, width = where[0], 2 if kind == "swap" else 1
            if i + width > len(steps):
                raise ValueError(f"{r['fault']}: results do not match the alarms file")
            names = tuple(steps[i:i + width])
            # the second HMI_CLEAR in a list is a different step from the first
            nth = sum(tuple(steps[j:j + width]) == names for j in range(i))
            variant = (kind, names, nth)
            omits[r["fault"], r.get("cause"), r["delay"]] += kind == "omit"
        keyed[r["fault"], r.get("cause"), r["delay"], variant] = r
    for (fault, _, _), count in omits.items():
        if count != len(alarms.get(numbers.get(fault), {"steps": []})["steps"]):
            raise ValueError(f"{fault}: results do not match the alarms file")
    return keyed


def removed(old_alarms, new_alarms, numbers):
    """Lines naming protected steps that the new lists no longer have."""
    lines = []
    for name, number in numbers.items():
        before, after = (Counter(a.get(number, {"steps": []})["steps"]) for a in (old_alarms, new_alarms))
        lines += [f"{name}: {step} was removed from the written list" for step in before - after if protected(step)]
    return lines


def compare(old, new):
    """Lines saying what stopped working, from two by_name() dictionaries. Empty = nothing broke."""
    found = {}  # message -> start moments that show it
    # a list that no longer works makes every variant of it fail too: report the list once
    broken = {(f, c, d) for (f, c, d, v), r in new.items()
              if v == ("none",) and r["result"] != "OK" and old.get((f, c, d, v), {}).get("result") == "OK"}
    for key, before in old.items():
        fault, cause, delay, variant = key
        after = new.get(key)
        if variant != ("none",) and (fault, cause, delay) in broken:
            continue
        who = f"{fault} (cause {cause})" if cause else fault
        what = "following the list" if variant == ("none",) else (
            f"leaving out {variant[1][0]}" if variant[0] == "omit" else f"swapping {' and '.join(variant[1])}")
        message = None
        if after is None:
            # left-out and swapped drills vanish when a list is edited or --quick is used; that is not a break
            if variant == ("none",) and before["result"] == "OK":
                message = f"{who}: no longer drilled"
        # UNSAFE to EXPOSED is an improvement only if the person was already exposed
        elif (after["result"] in HARM and before["result"] != after["result"]
              and not (before["result"] == "UNSAFE" and after["result"] == "EXPOSED" and before.get("exposed"))):
            message = f"{who}: {what} is now {after['result']} (was {before['result']}): {after['detail']}"
        elif variant == ("none",):
            if before["result"] == "OK" and after["result"] != "OK":
                message = f"{who}: {what} stopped working, {after['result']}: {after['detail']}"
            elif before.get("alarm") == fault and after.get("alarm") != fault:
                message = f"{who}: screen now shows {after.get('alarm', 'no alarm')}"
        elif variant[0] == "omit" and before["result"] != "OK" and after["result"] == "OK":
            message = f"{who}: {what} is no longer caught (was {before['result']})"
        messages = [message] if message else []
        # Its own check, so it never hides another line. An old file with no "exposed" counts as not exposed,
        # unless its result already said so; an EXPOSED result is reported above.
        if (after is not None and after.get("exposed") and after["result"] != "EXPOSED"
                and not before.get("exposed") and before["result"] != "EXPOSED"):
            messages.append(f"{who}: {what} now also exposes a person ({after['result']})")
        for line in messages:
            found.setdefault(line, []).append(delay)
    return [f"{message}  [{len(delays)} moment{'s' if len(delays) > 1 else ''}]" for message, delays in found.items()]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("results", nargs="*", type=Path, help="old.json new.json")
    parser.add_argument("--old-alarms", type=Path, default=drill.ROOT / "alarms.json")
    parser.add_argument("--new-alarms", type=Path, default=drill.ROOT / "alarms.json")
    parser.add_argument("--so", type=Path, default=drill.TOOLS / "cell.so")
    parser.add_argument("--old-so", type=Path)
    parser.add_argument("--new-so", type=Path)
    args = parser.parse_args(argv)
    if len(args.results) not in (0, 2):
        parser.error("give two result files, or none to run the drills")
    if not args.results and args.old_alarms == args.new_alarms and args.old_so == args.new_so:
        parser.error("nothing differs: give --old-alarms/--new-alarms or --old-so/--new-so")
    try:
        sides, lists = [], []
        for i, (alarms_file, so) in enumerate(((args.old_alarms, args.old_so), (args.new_alarms, args.new_so))):
            alarms = json.loads(alarms_file.read_text(encoding="utf-8"))
            if args.results:
                results = json.loads(args.results[i].read_text(encoding="utf-8"))
            else:
                if not (so or args.so).is_file():
                    raise ValueError(f"no PLC library at {so or args.so}")
                results = drill.run_all(alarms, so or args.so)[0]
            if not results:
                raise ValueError("no drills in the results")
            sides.append(by_name(results, alarms, fault_numbers()))
            lists.append(alarms)
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"cannot compare: {error}", file=sys.stderr)
        return 2
    lines = removed(*lists, fault_numbers()) + compare(*sides)
    for line in lines:
        print(line)
    print(f"{len(lines)} thing(s) stopped working or were removed." if lines else "Nothing that worked before is broken.")
    return 1 if lines else 0


if __name__ == "__main__":
    sys.exit(main())
