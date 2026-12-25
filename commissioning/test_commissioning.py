import re
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
import io_sheet  # noqa: E402

TYPES = io_sheet.TYPES.read_text(encoding="utf-8")


def rows(text):
    return [[c.strip() for c in line.strip()[1:-1].split("|")] for line in text.splitlines()
            if re.match(r"\| [A-Z]?\d", line)]


def test_sheet_is_current():
    assert io_sheet.OUT.read_text(encoding="utf-8") == io_sheet.build(), "run python commissioning/io_sheet.py again"


def test_every_plc_signal_is_on_the_sheet_once_and_untested():
    text = io_sheet.build()
    names = [f"Di.{n}" for n, _, _ in io_sheet.structs(TYPES)["ST_Inputs"]]
    names += [f"{s[3:]}.{n}" for s, _, _ in io_sheet.LINKS for n, _, _ in io_sheet.structs(TYPES).get(s, [])]
    assert len(names) >= 7
    for name in names:
        assert text.count(f"`{name}`") == 1
    assert io_sheet.MISSING not in text
    assert all(r[-3:] == ["", "", ""] for r in rows(text))      # nothing may look tested


def test_new_input_without_a_test_is_flagged():
    changed = TYPES.replace("xHomeSwitch  : BOOL;", "xHomeSwitch  : BOOL;\n    xDoorTwo : BOOL;")
    assert changed != TYPES
    assert f"`Di.xDoorTwo` | Field, PLC | {io_sheet.MISSING}" in io_sheet.sheet(changed, [])
    assert io_sheet.MISSING in io_sheet.sheet(TYPES, ["xNewLamp"])


def without_evidence(text):
    """FAT rows where result, date and evidence do not come together."""
    return [r[0] for r in rows(text) if len({bool(r[3]), bool(r[4]), bool(r[5])}) != 1]


def test_fat_has_no_result_without_evidence():
    text = (HERE / "FAT.md").read_text(encoding="utf-8")
    ids = [r[0] for r in rows(text)]
    assert len(ids) == len(set(ids)) >= 36 and all(len(r) == 7 for r in rows(text))
    assert without_evidence(text) == []
    assert {e for r in rows(text) for e in re.findall(r"E\d", r[5])} == {"E1", "E2", "E3"}


def test_planted_result_without_evidence_is_caught():
    text = (HERE / "FAT.md").read_text(encoding="utf-8")
    line = next(x for x in text.splitlines() if x.startswith("| D4 "))
    bad = text.replace(line, line.replace("|  |  |  |  |", "| As expected |  |  |  |"))
    assert without_evidence(bad) == ["D4"]


@pytest.mark.parametrize("change", ["", "| 8 | Robot handshake, faults, recovery | 3 | 99 |"])
def test_plan_hours(change):
    text = (HERE / "PLAN.md").read_text(encoding="utf-8")
    if change:
        text = re.sub(r"\| 8 \| Robot handshake, faults, recovery \| 3 \| 32 \|", change, text)
    work = {r[0]: ([] if r[2] == "-" else r[2].split(", "), int(r[3])) for r in rows(text) if r[0].isdigit()}

    def chain(i):
        return work[i][1] + max((chain(n) for n in work[i][0]), default=0)
    total, longest = map(int, re.search(r"Total: (\d+) h\. Longest chain: (\d+) h", text).groups())
    right = total == sum(h for _, h in work.values()) and longest == max(chain(i) for i in work)
    assert right != bool(change)        # a changed estimate must make the printed totals wrong
