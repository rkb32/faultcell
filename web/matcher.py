"""Offline operator helper: picks WHICH alarm a description means and returns the stored steps unchanged.

It never writes, reorders or edits steps. When unsure it declines ("call maintenance").
Any mention of a person, body part, injury or shock gets no steps, only the emergency message. A word that
is not in VOCABULARY also declines, so names and unforeseen wording cannot reach a restart procedure.
A cue is a tuple of regexes that must all match; each alarm scores its best cue.
"""
import ast
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CALL = "call maintenance"
MIN_SCORE = 2   # a lone vague word ("robot", "camera") is not enough
MAX_TEXT = 500

EMERGENCY = "Press E-stop and call emergency help."
IF_HURT = "If anyone is hurt or in danger, press E-stop and call emergency help."

# A person, body part, injury, shock or fire: no steps. "arm" is the robot only when written "robot arm".
PEOPLE = (r"\b(i|im|ive|me|my|mine|myself|we|us|our|you|your|he|him|his|she|her|hers|they|them|their|who"
          r"|some ?one|some ?body|any ?one|any ?body|every ?one|every ?body|no ?body|no one|person|people|man|men"
          r"|woman|women|guys?|lady|kid|child\w*|boy|girl|operators?|(co )?workers?|colleague|employee|staff|crew"
          r"|tech|technician|mechanic|electrician|engineer|supervisor|manager|friend|intern|victim"
          r"|hands?|fingers?|thumb|wrist|elbow|(?<!robot )arms?|shoulder|head|face|eyes?|neck|chest|torso|stomach"
          r"|legs?|knees?|ankle|foot|feet|toes?|hip|skin|hair|body|help)\b")
INJURY = (r"\b(hurt|injur|bleed|blood|pain|wound|amputat|fractur|broke\w* bone|cut|unconscious|passed out|faint"
          r"|breath|collaps|scream|trapped|crush|pinned|pinch|caught|entangl|pulled in|shock|electr\w*cut|zapp"
          r"|ambulance|medic|911|smoke|fire|burn|spark)")
# Questions about getting round a protection, or a hazard with no restart procedure
DANGER = r"leak|bypass|defeat|jumper|skip|safe to|override"

# Every word of a description must be one of these (or a number)
VOCABULARY = set("""
a about after again alarm all alone already also alone am amplifier an and answer answering any are arm around as
at automatically axis back bad barcode barcodes be been before being belt below between beyond big blinking block
blocked blocking box breaker broken but button by cabinet cage cam came camera can cannot carriage carton cell check
circuit clear closed code collided collision come comes complete completed completing connection contactor conveyor
crash crashed cycle dead did didn dirty display do does down drive drop dropped drops e earlier emergency empty
enable enabled encoder end error estop fail failed failing fails failure far fault faulted faults fell few find
finds fine finish finished fixture floor flipped following for found frame from froze frozen fuse gate give gives go
goes going gone got gripper guard halfway has have healthy here hit home homed homes homing hmi how idle if in into
is isn it item its itself job jam jammed jams just keeps label labels lamp last lens light limit line lost lying
machine make mid middle missing motion motor move moved moves moving mushroom never no not nothing now of off
offline ok okay on only open opened or out over overload overshot overtravel pallet panel part partway past path
pendant piece plc popped position power pressed problem program protection pushed q quit range read reading reads
reach reaches rear red reference relay released reply respond responding response robot run running s safety said
say says scanner screen see sensor servo showing shown shows shut side sign signal since sitting so something
standing start started station status still stop stopped stops stuck switch t tells than that the then there this
three through timed timeout times to top transfer travel trip tripped trips try trying turn twice two under
unreadable up vision waiting was way we wedged went what when where which while will with without won working
wrong yellow zone ajar door reason row could looks
""".split())

# "no jam", "nobody dropped a part", "breaker is fine": saying what is NOT wrong, so do not guess from those words
UNSURE = (r"\b(not|isn t|no|nobody|didn t|did not)( \w+){0,2} (open|opened|pressed|tripped|jam\w*|fault\w*|drop\w*)\b"
          r"|\b(fine|ok|okay|healthy|released|earlier)\b")

ESTOP = r"\b(e ?stop|emergency( stop)?|mushroom|red button)\b"
GATE = r"\b(gate|guard|door)\b"
ROBOT = r"\b(robot|arm)\b"
CAMERA = r"\b(camera|vision)\b"
LABEL = r"\b(labels?|barcodes?)\b"
DRIVE = r"\b(servo|drive)\b"
HOME = r"\b(home|homed|homing)\b"

CUES = {
    "1": [(3, ESTOP), (3, r"\bbutton\b", r"\bpushed in\b")],
    "2": [(3, GATE, r"\b(open|opened|not shut|not closed|ajar)\b")],
    "3": [(4, r"\bbreaker\b", r"^(?!.*\b(camera|vision|drive|servo|robot)\b)"), (3, r"\bmotor\b", r"\b(tripped|trip|overload|protection)\b")],
    "4": [(3, r"\b(jam|jammed|wedged)\b"), (3, r"\bfollowing error\b"),
          (2, r"\b(pallet|conveyor|axis|transfer)\b", r"\b(stuck|block\w*)\b")],
    "5": [(3, r"\bover ?travel\w*"), (3, r"\blimit\b"), (2, r"\b(past|beyond) the end\b"), (2, r"\bovershot\b")],
    "6": [(3, r"\bhoming\b", r"\b(fail\w*|timed? ?out|error)\b"), (3, r"\bhome (switch|sensor)\b"),
          (3, r"\b(cannot|can t|won t|will not|never|does not) (find|finds|reach) (the )?home\b"),
          (3, r"\b(cannot|can t|won t|will not) home\b")],
    "7": [(3, r"\bsafety (relay|circuit|contactor)\b"), (3, r"\brelay\b", r"\b(drop\w*|out|off)\b")],
    "8": [(3, ROBOT, r"\b(faults?|faulted|error|crash\w*|collision|collided|hit)\b")],
    "9": [(3, ROBOT, r"\b(halfway|mid|partway|froze|frozen|timeout|timed out)\b"),
          (3, ROBOT, r"\b(never|not|didn t) (finish\w*|complet\w*)\b")],
    "10": [(3, r"\b(part|piece)\b", r"\b(drop\w*|lost|fell|lying|missing)\b"),
           (3, r"\bgripper\b", r"\b(empty|lost|nothing)\b")],
    "11": [(3, CAMERA, r"\b(not (answer\w*|respond\w*)|no (answer|response|reply)|timeout|timed out|dead|offline)\b")],
    "12": [(3, LABEL), (3, r"\bno ?read\b"), (3, CAMERA, r"\b(read|lens|dirty)\b")],
    "13": [(4, ROBOT, r"\bnot (at )?home\b"), (4, r"\bwaiting\b", r"\b(home|robot)\b"),
           (4, ROBOT, r"\bhome signal\b"), (3, r"\bsays it is not\b", HOME)],
    "14": [(4, DRIVE, r"\b(not (respond\w*|answer\w*|enabl\w*)|fault|dead|won t enable)\b"),
           (3, r"\b(motor|drive) won t enable\b")],
}


def load_alarms(path=ROOT / "alarms.json"):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def screen_text(path=ROOT / "hmi/build.py"):
    """Step code -> the wording on the HMI Recovery page, read (not imported) from hmi/build.py."""
    try:
        for node in ast.parse(Path(path).read_text(encoding="utf-8")).body:
            if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "STEPS":
                return {k.value: v.elts[0].value for k, v in zip(node.value.keys, node.value.values)}
    except (OSError, SyntaxError, AttributeError, IndexError):
        pass
    return {}


def normalise(text):
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text.lower().replace("’", "'")).split())


def emergency(words):
    return bool(re.search(PEOPLE, words) or re.search(INJURY, words))


def unknown(text):
    """True for anything not fully understood: too long, other alphabets, or a word outside VOCABULARY."""
    return (len(text) > MAX_TEXT or any(c.isalpha() and not c.isascii() for c in text)
            or any(w not in VOCABULARY and not re.fullmatch(r"q?\d+", w) for w in normalise(text).split()))


def match(text):
    """Alarm number as a string, or None to decline."""
    words = normalise(text)
    if emergency(words) or re.search(rf"\b({DANGER})", words) or unknown(text):
        return None
    if re.search(UNSURE, words):
        return None
    scores = {}
    for number, cues in CUES.items():
        hits = [weight for weight, *patterns in cues if all(re.search(p, words) for p in patterns)]
        if hits:
            scores[number] = max(hits)
    ranked = sorted(scores.items(), key=lambda item: -item[1])
    if not ranked or ranked[0][1] < MIN_SCORE or (len(ranked) > 1 and ranked[1][1] == ranked[0][1]):
        return None
    return ranked[0][0]


def answer(text, alarms):
    """The reply as data: {"alarm": None} to decline, else the stored name and steps, untouched."""
    if emergency(normalise(text)):
        return {"alarm": None, "message": EMERGENCY}
    number = match(text)
    if number is None or number not in alarms:
        return {"alarm": None, "message": f"I am not sure which alarm this is: {CALL}. {IF_HURT}"}
    return {"alarm": number, "name": alarms[number]["name"], "steps": list(alarms[number]["steps"])}


def main():
    alarms, wording = load_alarms(), screen_text()
    while True:
        try:
            text = input("What do you see? ")
        except (EOFError, KeyboardInterrupt):
            return
        reply = answer(text, alarms)
        if reply["alarm"] is None:
            print(reply["message"])
            continue
        print(f"Alarm {reply['alarm']}: {reply['name']}. Check this matches the alarm on the screen.")
        for i, step in enumerate(reply["steps"], 1):
            print(f"  {i}. {step}  {wording.get(step, '')}")


if __name__ == "__main__":
    main()
