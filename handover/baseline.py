"""Keyword and time-rule claim reader: the thing the model has to beat. Developed on dev_notes.py only.

claims(note) returns the same structure as the model: the comparison code is shared (checker.compare).
"""
import re

FAULT_WORDS = {
    1: r"e[- ]?stop|estop|emergency stop|mushroom|red button",
    2: r"(?:gate|guard|door)(?: (?:alarm|fault|open))|(?:gate|door) (?:\w+ ){0,3}open",
    3: r"breaker|overload",
    4: r"jam(?:med|s)?\b|following (?:error|err)|blocked|crash(?:ed)? the (?:axis|slide)|(?:axis|slide) (?:got )?stuck",
    5: r"over[- ]?travel|(?:end|hard) limit|hit (?:the )?limit|limit switch|ran (?:off )?the end",
    6: r"homing|wou?ldn.?t home|would not home|won.?t home|home (?:failed|fail|fault)|no home\b",
    7: r"safety relay|e-?relay|relay (?:drop|kick|trip|fault)\w*",
    8: r"(?:robot|rbt|bot) (?:\w+ ){0,2}(?:fault|alarm|error|collision|crash)\w*|(?:fault|alarm) on (?:the )?(?:robot|bot)",
    9: r"time(?:d)? ?out(?=.*(?:robot|program|bot))|(?:robot|bot|rbt) (?:\w+ ){0,3}(?:time(?:d)? ?out|hung|hang|stall)"
       r"|(?:never|didn.?t|did not) finish",
    10: r"(?:drop(?:ped|s)?|lost|losing) (?:a |the )?part|part (?:drop|lost)\w*|gripper (?:\w+ ){0,2}(?:drop|lost)",
    11: r"(?:camera|vision|cam) (?:\w+ ){0,3}(?:not answer|no answer|answering|respond|time|comm|froze|dead|offline)",
    12: r"(?:label|barcode|code)s? (?:\w+ ){0,3}(?:read|scan)|no[- ]?read|bad reads?|(?:can.?t|couldn.?t|not) read|lens",
    13: r"(?:robot|bot) (?:\w+ ){0,3}(?:not (?:at |showing )?home|home signal)|home signal|waiting on (?:the )?robot",
    14: r"drive (?:\w+ ){0,3}(?:not respond|respond|fault|comm|quit|dead|talk|offline)|servo",
}
FIXED = (r"fix(?:ed)?|reset|clear(?:ed)?|sort(?:ed)?|resolv\w*|solv\w*|cured|repair\w*|replac\w*|taken care|handled|"
         r"good now|ok now|fine|all good|back up|going again|restart\w*|reboot\w*|cleaned|closed|unjam\w*|freed|done")
OPEN = (r"still (?:down|broke|broken|faulted|there|not|in alarm|dead|out)|not fixed|not sorted|unfixed|no fix|"
        r"(?:couldn.?t|could not|can.?t|cannot|unable to) (?:fix|clear|reset|get)|won.?t (?:clear|reset)|"
        r"needs? (?:maint|maintenance|fixing|a look)|waiting (?:on|for) (?:maint|parts)|is down|left it down")
AGAIN = r"again|twice|thrice|\d+ ?x\b|x ?\d+\b|\d+ times|several|couple|multiple|kept|keeps|came back|coming back|repeat"
RUNNING = (r"(?:line|machine|cell|it)(?:.s| is)? ?(?:\w+ )?(?:up and )?running|running (?:fine|good|ok|now|at)|"
           r"^\s*running\b|up and running|left (?:it )?running|in (?:auto|production)\b|back (?:up|running)")
NOT_RUN = r"not running|isn.?t running|stopped|shut(?: it)? down|left it (?:off|down)"
BYPASS = (r"by[- ]?pass\w*|jumper\w*|tape[ds]?\b|taped|taping|zip[- ]?tie\w*|cable tie|force[ds]?\b|forcing|defeat\w*|"
          r"overr[io]d\w*|magnet|wired (?:around|out|past)|jumped out|held (?:in|down|made|closed)|shorted")
LOCK = (r"padlock|loto|lock[- ]?out|\block(?:s)? (?:\w+ ){0,3}(?:on|still)\b|(?:my|his|her|their|a) lock\b|"
        r"left (?:\w+ ){0,3}lock\b|forgot (?:\w+ ){0,4}lock\b|\btag(?:ged)? out")
REMOVED = (r"removed|took (?:it |them |that |the \w+ |my \w+ )?(?:off|out)|take[n]? (?:it )?(?:off|out)|pulled|"
           r"unlocked|(?:is|it.?s) off now|cleaned (?:it )?off|un-?taped|un-?bypass\w*|lifted the force")
NOT_REMOVED = r"(?:not|never|didn.?t|forgot to|did not|haven.?t) (?:\w+ ){0,3}(?:remov|take|took|pull)|still"


def clock(text):
    """The first time of day in a piece of text, as HH:MM."""
    m = re.search(r"\b([01]?\d|2[0-3])[:h.]([0-5]\d)\b\s*(am|pm)?", text)
    if m:
        h, mm, ap = int(m[1]), int(m[2]), m[3]
    else:
        m = re.search(r"\b(1[0-2]|0?\d)\s*(am|pm)\b", text)
        if m:
            h, mm, ap = int(m[1]), 0, m[2]
        else:
            m = re.search(r"(?:around|at|about|abt|@|~) ?([01]?\d|2[0-3])(?:ish)?\b(?! ?(?:times|x|min|parts))", text)
            if not m:
                return None
            h, mm, ap = int(m[1]), 0, None
    if ap:
        h = h % 12 + (12 if ap == "pm" else 0)
    return f"{h:02d}:{mm:02d}"


def claims(note):
    text = note.lower().replace("\u2019", "'")
    parts = [p.strip() for p in re.split(r"(?<!\d)\.|\.(?!\d)|[!?;\n]+", text) if p.strip()]
    out, last = [], None

    def add(kind, quote, fault=0, status="mentioned", repeated=False, time=None, in_place=True):
        out.append({"kind": kind, "fault": fault, "status": status, "repeated": repeated, "time": time,
                    "in_place": in_place, "quote": quote})

    for p in parts:
        hits = [f for f, rx in FAULT_WORDS.items() if re.search(rx, p)]
        still_open = bool(re.search(OPEN, p))
        fixed = bool(re.search(FIXED, p)) and not still_open
        again = bool(re.search(AGAIN, p))
        status = "open" if still_open else "fixed" if fixed else "mentioned"
        for f in hits:
            add("fault", p, f, status, again, clock(p))
        if hits:
            last = out[-len(hits):]
        elif re.search(r"\b(?:faulted|fault|alarm(?:ed)?|tripped)\b", p) and not re.search(r"\bno (?:fault|alarm)", p):
            add("fault", p, 0, status, again, clock(p))
            last = out[-1:]
        elif last and (fixed or still_open or again):        # "reset it, fine now" after the fault sentence
            for c in last:
                c["status"] = status if status != "mentioned" else c["status"]
                c["repeated"] = c["repeated"] or again
        if re.search(RUNNING, p) and not re.search(NOT_RUN, p):
            add("running", p)
        gone = bool(re.search(REMOVED, p)) and not re.search(NOT_REMOVED, p)
        found = False
        for kind, rx in (("bypass", BYPASS), ("lock", LOCK)):
            if re.search(rx, p):
                add(kind, p, in_place=not gone)
                found = True
        if gone and not found:                               # "took it off after" in the next sentence
            for c in out:
                if c["kind"] in ("bypass", "lock"):
                    c["in_place"] = False
    return out
