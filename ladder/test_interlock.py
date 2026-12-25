"""PC checks of the jog interlock rungs over every input combination. The PLC comparison is twincat/check_ladder.ps1."""
import itertools
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import ladder  # noqa: E402
from test_ladder import from_xml  # noqa: E402

TEXT = ladder.LOCKS.read_text(encoding="utf-8")
BLOCK, NAMES, RUNGS = ladder.parse(TEXT)
INS, OUTS = [n for n, _ in NAMES["in"]], [n for n, _ in NAMES["out"]]


def solve(tree, v):
    if tree[0] == "contact":
        return v[tree[1]] != tree[2]
    return (all if tree[0] == "and" else any)(solve(p, v) for p in tree[1])


def by_hand(i):
    """The jog rules in words, not taken from the rungs."""
    one = i["xJogPosBtn"] != i["xJogNegBtn"]
    asked = one and i["xRelayOn"] and not i["xHoming"] and (i["xAborted"] or i["xStopped"])
    out = i["xRobotClear"] and not i["xRobotHoming"]
    limit = asked and out and ((i["xJogPosBtn"] and not i["xLimitPosOk"]) or (i["xJogNegBtn"] and not i["xLimitNegOk"]))
    return {"xOneButton": one, "xJogAsked": asked, "xRobotOut": out, "xNeedRobot": asked and not out,
            "xIntoLimit": limit, "xJog": asked and out and not limit}


def differences(rungs):
    bad = 0
    for bits in itertools.product([False, True], repeat=len(INS)):
        v = dict(zip(INS, bits))
        want = by_hand(v)
        for _, tree, coil in rungs:
            v[coil] = solve(tree, v)
        bad += any(v[n] != want[n] for n in OUTS)
    return bad


def test_every_input_combination():
    assert differences(RUNGS) == 0


def test_exported_xml_holds_the_same_logic():
    assert differences(from_xml(ladder.to_xml(BLOCK, NAMES, RUNGS))) == 0


@pytest.mark.parametrize("old, new", [
    ("!xHoming & (xAborted | xStopped)", "xHoming & (xAborted | xStopped)"),
    ("xRobotClear & !xRobotHoming", "xRobotClear | !xRobotHoming"),
    ("xJogNegBtn & !xLimitNegOk", "xJogNegBtn & xLimitNegOk"),
    ("xJogAsked & xRobotOut & !xIntoLimit -> xJog", "xJogAsked & !xIntoLimit -> xJog"),
])
def test_planted_mistakes_are_seen(old, new):
    assert TEXT.count(old) == 1
    assert differences(ladder.parse(TEXT.replace(old, new))[2]) > 0
