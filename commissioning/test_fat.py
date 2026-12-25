"""Does fat.py pass only what it measured? The tests on the real PLC code need Linux or WSL with RuSTy."""
import json
import os
import shutil
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

import pytest

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
import fat  # noqa: E402

RUSTY = Path(os.environ.get("RUSTY_DIR", Path.home() / "faultcell-tools/rusty"))


class DeadPlc:
    """Accepts every command and never does anything."""
    enums = defaultdict(lambda: defaultdict(str))

    def __init__(self):
        self.tags = defaultdict(int)

    def read(self, tag):
        return self.tags[tag]

    def write(self, tag, value):
        self.tags[tag] = value

    def write_struct(self, group, values):
        for field, value in values.items():
            self.write(f"{group}.{field}", value)

    def run(self, seconds):
        pass


def test_a_machine_that_does_nothing_passes_nothing(tmp_path):
    wanted = set(fat.every_row()) - {"A4"}
    results = fat.run(DeadPlc, wanted, tmp_path / "d.db", repeat=10)
    assert set(results) == wanted                                   # every row is answered
    assert [name for name, r in results.items() if r[0] is True] == []
    assert all(results[name][0] is None and results[name][1] for name in fat.BLANK)


class StuckButtonPlc(DeadPlc):
    def __init__(self, limit=3.0, lamp_goes_off=True):
        super().__init__()
        self.held, self.limit, self.off = 0.0, limit, lamp_goes_off

    def run(self, seconds):
        self.held = self.held + seconds if self.tags["Sim.xRelayResetBtn"] else 0.0
        stuck = self.held >= self.limit
        self.tags["MAIN.fbPanel.xBtnStuck"] = stuck
        self.tags["Light.xResetLamp"] = not (stuck and self.off)


@pytest.mark.parametrize("plc, expected", [((), True), ((99.0,), False), ((1.0,), False), ((3.0, False), False)])
def test_stuck_button_row(plc, expected, tmp_path):
    assert fat.run(lambda: StuckButtonPlc(*plc), {"B10"}, tmp_path / "d.db")["B10"][0] is expected


@pytest.mark.parametrize("output, code, expected", [
    ("5 passed in 1s", 0, True), ("4 passed, 1 skipped in 1s", 0, None),
    ("1 failed, 4 passed in 1s", 1, False), ("ERROR collecting", 2, None)])
def test_a4_passes_only_when_every_test_ran(output, code, expected):
    command = [sys.executable, "-c", f"import sys; print({output!r}); sys.exit({code})"]
    assert fat.a4(command)[0] is expected


def test_rehearsal_cannot_write_the_fat_results():
    with pytest.raises(SystemExit):
        fat.main(["--so", "cell.so"])


# ----- against the real PLC code -----
needs_rusty = pytest.mark.skipif(not (RUSTY / "plc").exists() or not shutil.which("bash") or os.name == "nt",
                                 reason="needs RuSTy on Linux or WSL")


def rehearse(folder, rows, change=None):
    """Builds the PLC code, with one planted change if asked, and runs fat.py on it in a new process."""
    source = shutil.copytree(fat.ROOT / "plc", folder / "plc", ignore=shutil.ignore_patterns("nc"))
    if change:
        file, old, new = change
        text = (source / file).read_text(encoding="utf-8")
        assert text.count(old) == 1, old
        (source / file).write_text(text.replace(old, new), encoding="utf-8")
    subprocess.run(["bash", str(fat.ROOT / "build.sh"), str(source), str(folder / "cell.so")], check=True,
                   capture_output=True)
    out = folder / "out.jsonl"
    done = subprocess.run([sys.executable, str(HERE / "fat.py"), "--so", str(folder / "cell.so"), "--out", str(out),
                           "--only", ",".join(rows)], capture_output=True, text=True, timeout=900)
    return done.returncode, {r["row"]: r for r in map(json.loads, out.read_text(encoding="utf-8").splitlines())}


@needs_rusty
def test_every_scripted_row_on_the_pc_build(tmp_path):
    code, got = rehearse(tmp_path, [name for name in fat.every_row() if name != "A4"])
    blank = set(fat.BLANK) | {"B10", "C13", "C14"}  # B10, C13: values inside the program; C14: one run only
    assert {name: r["actual"] for name, r in got.items() if r["pass"] is False} == {} and code == 0
    assert {name for name, r in got.items() if r["pass"] is None} == blank
    assert all(r["evidence"] and r["target"] == "PC build" for name, r in got.items() if name not in blank)


@needs_rusty
@pytest.mark.parametrize("row, change", [
    ("B4", ("control.st", "Hmi.nBlock := E_Block.NOT_HOMED;", "eState := E_State.RESETTING;")),
    ("B9", ("control.st", "IF fbLocks.xIntoLimit THEN Hmi.nBlock := E_Block.JOG_INTO_LIMIT; END_IF", "")),
    ("C2", ("control.st", ":= NOT Di.xGateClosed;", ":= FALSE;")),
    ("D1", ("control.st", "NOT xRobotClear OR xRobotHomeReq THEN", "FALSE THEN")),
])
def test_planted_defect_fails_its_row(row, change, tmp_path):
    code, got = rehearse(tmp_path, [row], change)
    assert code == 1 and got[row]["pass"] is False, got[row]["actual"]
