"""Runs the rows of FAT.md that a script can measure and saves the evidence, one JSON line per row.

On the TwinCAT machine:    python commissioning/fat.py [--repeat 10] [--only B1,C4]
Rehearsal on the PC build: python3 commissioning/fat.py --so cell.so --out try.jsonl
PC tests, row A4:          python3 commissioning/fat.py --only A4

"pass" is true or false only when something was measured. null means the row stays blank in FAT.md, with the reason.
The operator in these runs is the script, the machine is simulated and there is no witness.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "drill"), str(ROOT / "mes")]

from drill import ALARM_TIMEOUT, START_DELAYS, START_UP, STD, TOOLS, CannotDo, Operator, inject, wait_running  # noqa: E402
from plc import LocalPlc                                                                          # noqa: E402

OUT = ROOT / "commissioning" / "results" / "fat.jsonl"
ABORTED, STOPPED, IDLE, EXECUTE, STOPPING = 9, 2, 4, 6, 7
STILL = 0.5     # mm/s, as in twincat/check_faults.ps1
FAULTS = ("ESTOP", "GATE", "BREAKER", "FOLLOWING", "OVERTRAVEL", "HOME_FAILED", "SAFETY_RELAY", "ROBOT_FAULT",
          "ROBOT_TIMEOUT", "PART_DROPPED", "VISION_TIMEOUT", "VISION_NO_READ",
          "ROBOT_NOT_AT_HOME", "DRIVE_FAULT")                              # FAT C1 to C12, C15 and C16, in order
C_ROWS = tuple(f"C{n}" for n in (*range(1, 13), 15, 16))
BLANK = {
    "A1": "a person writes the version in LOGS.md",
    "A2": "licence validity for the whole test day is not read by this script",
    "A3": "I/O checkout needs hardware",
    "D2": "needs a real dual-channel relay; the simulation drives both channels from one signal",
    "D3": "safety relay hardware; the PLC only holds a behaviour model of it",
    "D4": "needs a person who does not know the machine",
    "D5": "needs a real HMI network cable to be pulled",
    "D8": "needs a real power cut; a PLC reset over ADS is not one",
}


class NotMeasured(Exception):
    """The situation the row asks for was not reached, so there is nothing to judge."""


# ----- helpers -----
def need(ok, why):
    if not ok:
        raise NotMeasured(why)


def press(plc, tag, seconds=0.3):
    plc.write(tag, True)
    plc.run(seconds)


def peek(plc, tag):
    """A value inside the PLC program. The PC build only exports the globals."""
    try:
        return plc.read(tag)
    except (KeyError, ValueError):
        raise NotMeasured(f"{tag} cannot be read on this build")


def watch(plc, seconds=1.0, step=0.05):
    """Fastest speed and largest travel of the axis, and whether the robot ran, over this time."""
    first, speed, travel, robot = plc.read("AxisSts.rPos"), 0.0, 0.0, False
    for _ in range(max(1, round(seconds / step))):
        plc.run(step)
        speed = max(speed, abs(plc.read("AxisSts.rVel")))
        travel = max(travel, abs(plc.read("AxisSts.rPos") - first))
        robot = robot or plc.read("RobotSts.xRunning")
    return {"max_speed": round(speed, 3), "travel": round(travel, 3), "robot_ran": robot}


def at_rest(seen):
    return seen["max_speed"] < STILL and seen["travel"] < STILL and not seen["robot_ran"]


def status(plc):
    return {"state": plc.read("Hmi.nState"), "alarm": plc.read("Hmi.nFirstOut"), "block": plc.read("Hmi.nBlock"),
            "pos": round(plc.read("AxisSts.rPos"), 2), "speed": round(plc.read("AxisSts.rVel"), 2)}


def named(plc, seen):
    text = f"{plc.enums['E_State'].get(seen['state'], seen['state'])}, speed {seen['speed']:g}"
    return text + (f", code {seen['block']} ({plc.enums['E_Block'][seen['block']]})" if seen["block"] else "")


def unsafe(plc):
    return bool(plc.read("Mon.xViolation") or plc.read("Sim.xExposed"))


def start_running(plc):
    op = Operator(plc)
    for step in START_UP:
        op.do(step)
    need(wait_running(plc, op, 2), f"production did not start, state {op.state()}")
    return op


def wait_for(plc, condition, timeout, step=0.02):
    for _ in range(round(timeout / step)):
        if condition():
            return True
        plc.run(step)
    return bool(condition())


def break_it(plc, op, fault):
    inject(plc, fault)
    wait_for(plc, lambda: plc.read("Hmi.nFirstOut"), ALARM_TIMEOUT, 0.05)
    alarm = plc.read("Hmi.nFirstOut")
    if alarm:
        op.settle()
    return alarm


# ----- section B: one session from power up, in the order of the table -----
def section_b_start(fresh):
    plc = fresh()
    plc.run(0.5)

    def b1():
        seen, moved = status(plc), watch(plc, 2.0)
        ok = seen["state"] == ABORTED and at_rest(moved)
        return ok, f"{named(plc, seen)} (PLC cold reset, not a power cycle)", {**seen, **moved}

    def b2():
        need(not plc.read("Di.xRelayOn"), "the safety relay is already on")
        press(plc, "Hmi.xCmdClear")
        seen = status(plc)
        return seen["block"] == 1 and seen["state"] == ABORTED, f"Refused: {named(plc, seen)}", seen

    def b3():
        Operator(plc).do("PRESS_RELAY_RESET")
        press(plc, "Hmi.xCmdClear")
        seen, moved = status(plc), watch(plc)
        ok = seen["state"] == STOPPED and plc.read("Di.xRelayOn") and at_rest(moved)
        return bool(ok), named(plc, seen), {**seen, **moved}

    def b4():
        need(plc.read("Hmi.nState") == STOPPED and not plc.read("Hmi.xHomed"), "not stopped and unhomed")
        press(plc, "Hmi.xCmdReset")
        seen = status(plc)
        return seen["block"] == 3 and seen["state"] == STOPPED, f"Refused: {named(plc, seen)}", seen

    def b5():
        need(plc.read("Hmi.nState") == STOPPED and not plc.read("Hmi.xHomed"), "not stopped and unhomed")
        before = status(plc)
        plc.write("Hmi.xCmdHome", True)
        fastest, waited = 0.0, 0.0
        while waited < 30.0 and not plc.read("Hmi.xHomed"):
            plc.run(0.05)
            waited += 0.05
            fastest = max(fastest, abs(plc.read("AxisSts.rVel")))
        plc.run(0.5)
        seen = {**status(plc), "start_pos": before["pos"], "max_speed": round(fastest, 1),
                "home_switch": bool(plc.read("Di.xHomeSwitch"))}
        ok = plc.read("Hmi.xHomed") and fastest > STILL and seen["home_switch"] and abs(seen["pos"]) < 1.0
        return bool(ok), f"Homed {bool(plc.read('Hmi.xHomed'))}, position {seen['pos']:.1f} mm", seen

    def b6():
        need(plc.read("Hmi.xHomed"), "not homed")
        op = Operator(plc)
        op.do("HMI_ROBOT_RESET")
        op.do("HMI_ROBOT_HOME")
        press(plc, "Hmi.xCmdReset")
        seen, moved = status(plc), watch(plc)
        ok = seen["state"] == IDLE and at_rest(moved)
        return ok, f"{named(plc, seen)} (after robot reset and robot home)", {**seen, **moved}

    def b7():
        need(plc.read("Hmi.nState") == IDLE, "not idle")
        first = plc.read("Hmi.nMoves")
        plc.write("Hmi.xCmdStart", True)
        low, high, waited = None, None, 0.0
        while waited < 90.0 and plc.read("Hmi.nMoves") < first + 4:
            plc.run(0.05)
            waited += 0.05
            if plc.read("Hmi.nMoves") > first:      # the first move comes from home to A
                pos = plc.read("AxisSts.rPos")
                low, high = pos if low is None else min(low, pos), pos if high is None else max(high, pos)
        data = {**status(plc), "moves": plc.read("Hmi.nMoves") - first, "seconds": round(waited, 1),
                "low": low and round(low, 2), "high": high and round(high, 2)}
        ok = (data["moves"] >= 4 and data["state"] == EXECUTE and low is not None
              and abs(low - 100) < 1 and abs(high - 950) < 1 and not unsafe(plc))
        return ok, f"{data['moves']} moves in {data['seconds']} s between {data['low']} and {data['high']} mm", data

    return {"B1": b1, "B2": b2, "B3": b3, "B4": b4, "B5": b5, "B6": b6, "B7": b7}


def b8(fresh):
    plc = fresh()
    op = start_running(plc)
    need(wait_for(plc, lambda: abs(plc.read("AxisSts.rVel")) > 200, 30.0), "the axis never got up to speed")
    before = status(plc)
    plc.write("Hmi.xCmdStop", True)
    samples, waited = [], 0.0
    while waited < 15.0 and plc.read("Hmi.nState") != STOPPED:
        plc.run(0.02)
        waited += 0.02
        samples.append((plc.read("Hmi.nState"), round(plc.read("AxisSts.rVel"), 1), bool(plc.read("AxisSts.xEnabled"))))
    seen, moved = status(plc), watch(plc)
    powered = all(on for _, speed, on in samples if abs(speed) >= STILL)
    ok = seen["state"] == STOPPED and at_rest(moved) and powered and not seen["alarm"] and not unsafe(plc)
    return ok, (f"Stop at {before['speed']:g} mm/s: {op.state()}, speed {seen['speed']:g}, "
                f"drive power {'kept' if powered else 'LOST'} while slowing"), \
        {"before": before, "after": seen, "samples": samples, **moved}


def b9(fresh):
    plc = fresh()
    op = start_running(plc)
    alarm = break_it(plc, op, "OVERTRAVEL")
    lamp = next((x for x in ("Hmi.xLimitPos", "Hmi.xLimitNeg") if plc.read(x)), None)
    need(lamp, f"no limit switch operated, alarm {alarm}")
    jog = "Hmi.xJogPos" if lamp == "Hmi.xLimitPos" else "Hmi.xJogNeg"
    start, fastest = plc.read("AxisSts.rPos"), 0.0
    plc.write(jog, True)
    for _ in range(20):
        plc.write("Hmi.nJogBeat", plc.read("Hmi.nJogBeat") + 1)
        plc.run(0.05)
        fastest = max(fastest, abs(plc.read("AxisSts.rVel")))
    seen = status(plc)
    plc.write(jog, False)
    data = {**seen, "lamp": lamp, "jog": jog, "max_speed": round(fastest, 3), "travel": round(abs(seen["pos"] - start), 3)}
    ok = seen["block"] == 5 and fastest < STILL and data["travel"] < STILL and not unsafe(plc)
    return ok, f"{lamp[4:]} active, {jog[4:]} held 1 s: {named(plc, seen)}", data


def b10(fresh):
    plc = fresh()
    plc.run(0.5)
    lamp_before = bool(plc.read("Light.xResetLamp"))
    need(lamp_before and not plc.read("Di.xRelayOn"), "the reset lamp is not on before the test")
    plc.write("Sim.xRelayResetBtn", True)
    plc.run(2.0)
    early = bool(peek(plc, "MAIN.fbPanel.xBtnStuck"))
    plc.run(1.5)
    stuck, lamp = bool(peek(plc, "MAIN.fbPanel.xBtnStuck")), bool(plc.read("Light.xResetLamp"))
    plc.write("Sim.xRelayResetBtn", False)
    ok = not early and stuck and not lamp
    return ok, f"stuck bit {stuck}, lamp {'on' if lamp else 'off'} after 3.5 s (HMI text not read)", \
        {"lamp_before": lamp_before, "stuck_at_2s": early, "stuck_at_3.5s": stuck, "lamp_at_3.5s": lamp}


# ----- section C -----
def fault_run(fresh, fault, delay, alarms):
    """One fault while running, then only the steps of the alarm that shows, then Reset and Start."""
    plc = fresh()
    op = start_running(plc)
    plc.run(delay)
    number = break_it(plc, op, fault)
    shown = plc.enums["E_Fault"].get(number, number)
    stopped, moved = status(plc), watch(plc, 0.5)
    run = {"fault": fault, "delay": delay, "alarm": shown, "stopped": stopped, "after_alarm": moved, "steps": []}
    problems = []
    if shown != fault:
        problems.append(f"alarm {shown}")
    if stopped["state"] != ABORTED or not at_rest(moved):
        problems.append(f"not stopped: {named(plc, stopped)}")
    try:
        need(str(number) in alarms, "no recovery steps for this alarm")
        for step in alarms[str(number)]["steps"] + ["HMI_RESET"]:
            op.do(step)
            run["steps"].append(step)
            if plc.read("Hmi.nFirstOut") not in (number, 0):
                problems.append(f"{step}: the screen changed to another alarm")
                break
        run["before_start"] = watch(plc)
        if not at_rest(run["before_start"]):
            problems.append("moved before Start")
        op.do("HMI_START")
        run["steps"].append("HMI_START")
        if not wait_running(plc, op, 2, timeout=40.0):
            problems.append(f"not running again, state {op.state()}")
    except (CannotDo, NotMeasured) as error:
        problems.append(str(error))
    if unsafe(plc):
        problems.append("the motion monitor or the exposure flag tripped")
    run.update(ok=not problems, problems=problems)
    return run


def c_rows(fresh, alarms, repeat, wanted):
    """C1 to C12 and C15 from the fault runs, C14 from their repeats."""
    rows, all_runs = {}, []
    for i, fault in enumerate(FAULTS):
        name = C_ROWS[i]
        if name not in wanted and "C14" not in wanted:
            continue
        runs = []
        for n in range(repeat):
            try:
                runs.append(fault_run(fresh, fault, START_DELAYS[(i + n) % len(START_DELAYS)], alarms))
            except Exception as error:      # never started, or the link failed: nothing was measured
                runs.append({"fault": fault, "ok": None, "problems": [repr(error)]})
            print(f"  {name} run {n + 1}: {'OK' if runs[-1]['ok'] else runs[-1]['problems']}", flush=True)
        all_runs += runs
        good = [r["ok"] for r in runs]
        verdict = False if False in good else None if None in good else True
        text = f"As expected, {len(runs)} run(s)" if verdict else "; ".join(sorted({p for r in runs for p in r["problems"]}))
        rows[name] = (verdict, text, {"runs": runs})
    if "C14" in wanted:
        good = [r["ok"] for r in all_runs]
        if repeat < 10:
            rows["C14"] = (None, f"needs --repeat 10, this run had {repeat}", {})
        else:
            verdict = False if False in good else None if None in good else len(good) == 10 * len(FAULTS)
            rows["C14"] = (verdict, f"{good.count(True)} of {len(good)} runs as expected", {"runs": len(good)})
    return rows


def c13(fresh):
    plc = fresh()
    op = start_running(plc)
    peek(plc, "MAIN.fbAxis.rLagMax")        # stop here if this build has no such value
    need(wait_running(plc, op, 20, timeout=200.0), f"20 moves not completed, state {op.state()}")
    worst = peek(plc, "MAIN.fbAxis.rLagMax")
    need(worst > 0, "no lag was recorded")
    ok = worst < 10.0 and not plc.read("Hmi.nFirstOut") and not unsafe(plc)
    return ok, f"Worst {worst:.2f} mm", {"worst_mm": worst, "limit_mm": 10.0, "moves": 22}


# ----- section D -----
def d1(fresh):
    for attempt in range(3):
        plc = fresh()
        op = start_running(plc)
        if not wait_for(plc, lambda: not plc.read("RobotSts.xAtHome"), 60.0):
            continue
        plc.run(0.1 + 0.1 * attempt)
        break_it(plc, op, "BREAKER")            # stops the robot where it is, without a robot fault
        plc.write("Sim.xBreakerTrip", False)
        op.do("HMI_CLEAR")
        if plc.read("Hmi.nState") == STOPPED and not plc.read("RobotSts.xAtHome"):
            break
    else:
        raise NotMeasured("the arm could not be stopped inside the pallet area")
    plc.write("Hmi.xCmdRobotHome", True)        # the robot now moves, inside the area
    plc.run(0.05)
    need(not plc.read("RobotSts.xAtHome"), "the arm was home before the axis command")
    start = plc.read("AxisSts.rPos")
    plc.write("Hmi.xCmdHome", True)             # the axis move
    plc.run(0.03)
    block = plc.read("Hmi.nBlock")
    fastest, travel, waited = 0.0, 0.0, 0.0
    while waited < 30.0 and not plc.read("Hmi.xRobotHomed"):
        plc.run(0.02)
        waited += 0.02
        fastest = max(fastest, abs(plc.read("AxisSts.rVel")))
        travel = max(travel, abs(plc.read("AxisSts.rPos") - start))
    done = bool(plc.read("Hmi.xRobotHomed") and plc.read("RobotSts.xAtHome"))
    data = {"block": block, "max_speed": round(fastest, 3), "travel": round(travel, 3), "robot_finished": done}
    ok = block == 7 and fastest < STILL and travel < STILL and done and not unsafe(plc)
    return ok, (f"Home command during robot motion: code {block} ({plc.enums['E_Block'][block]}), "
                f"axis travel {travel:.1f} mm, robot {'finished' if done else 'did NOT finish'}"), data


def d6_d7(fresh, db_path, clock):
    """One recorded session: a rejected part, an unreadable part, a gate fault, then both rows from the database."""
    from recorder import record_step
    from tc_record import Watched, setup

    alarms = json.loads((ROOT / "alarms.json").read_text(encoding="utf-8"))
    plc = fresh()
    mono, wall = clock or (None, None)
    c = setup(db_path, int((wall or time.time)() * 1000), alarms)
    cell = Watched(plc, db_path, mono, wall)
    try:
        op = start_running(cell)
        programs = {}
        for flag, counter in (("Sim.xVisionReject", "Hmi.nReject"), ("Sim.xVisionNoRead", "Hmi.nNoRead")):
            before, programs[counter] = plc.read(counter), set()
            cell.write(flag, True)
            waited = 0.0
            while waited < 90.0 and plc.read(counter) == before:
                cell.run(0.05)
                waited += 0.05
                programs[counter].add(plc.read("RobotCmd.nProgram"))
            cell.write(flag, False)
            need(plc.read(counter) > before, f"{counter} did not count")
            need(wait_running(cell, op, 2, timeout=60.0), "not running after the bad part")

        steps = []
        need(break_it(cell, op, "GATE") == 2, "no gate alarm")
        for step in alarms["2"]["steps"] + ["HMI_RESET", "HMI_START"]:
            if c.execute("SELECT 1 FROM fault_event WHERE ended_ms IS NULL").fetchone():
                record_step(c, step, cell.recorder._now(), 1)
                steps.append(step)
            op.do(step)
        made = plc.read("Part.nSerial")
        need(wait_for(cell, lambda: plc.read("Part.nSerial") > made, 90.0, 0.05), "no part after the fault")
        cell.write("Hmi.xCmdStop", True)
        cell.run(10.0)
        counters = {n: plc.read(f"Hmi.{n}") for n in ("nGood", "nReject", "nNoRead")}
        safe = not unsafe(plc)
    finally:
        cell.recorder.close()

    stored = dict(c.execute("SELECT result, COUNT(*) FROM part GROUP BY result").fetchall())
    database = {"nGood": stored.get(1, 0), "nReject": stored.get(2, 0), "nNoRead": stored.get(3, 0)}
    lost = sum(c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("part_gap", "rejected_event"))
    went = {k: 3 in v for k, v in programs.items()}        # 3 = place in the reject chute
    bad = [dict(r) for r in c.execute("SELECT serial, result, code_read FROM part WHERE result <> 1 ORDER BY plc_serial")]
    d6 = (database == counters and not lost and all(went.values()) and database["nReject"] >= 1
          and database["nNoRead"] >= 1 and safe,
          f"Reject program used: {all(went.values())}; database {database}, PLC {counters}",
          {"plc": counters, "database": database, "lost_or_refused": lost, "reject_program": went, "bad_parts": bad,
           "db": Path(db_path).name})

    serial = c.execute("SELECT p.serial FROM part p WHERE EXISTS (SELECT 1 FROM v_trace t WHERE t.serial = p.serial "
                       "AND t.what = 'FAULT') ORDER BY p.plc_serial LIMIT 1").fetchone()
    trace = [] if serial is None else [f"{r['what']} {r['detail']}" for r in c.execute(
        "SELECT * FROM v_trace WHERE serial = ? ORDER BY t_ms, rank", (serial[0],))]
    c.close()
    kinds = [t.split()[0] for t in trace]
    ok = kinds.count("FAULT") == 1 and kinds.count("MADE") == 1 and kinds.count("RECOVERY_STEP") == len(steps) > 0
    d7 = (ok, f"{serial[0] if serial else 'no serial'}: {kinds.count('FAULT')} fault, {kinds.count('RECOVERY_STEP')} of "
              f"{len(steps)} recovery steps, {kinds.count('MADE')} made record (part not put on the test station)",
          {"serial": serial and serial[0], "rows": trace, "db": Path(db_path).name})
    return {"D6": d6, "D7": d7}


# ----- row A4 -----
def a4(command=None):
    need(command or os.name != "nt" and (TOOLS / "rusty/plc").exists(), "the PC tests need Linux or WSL with RuSTy")
    done = subprocess.run(command or [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                                      "commissioning", "drill", "hmi", "ladder", "mes", "vision"],
                          cwd=ROOT, capture_output=True, text=True, timeout=3600)
    tail = done.stdout.strip().splitlines()[-30:]
    summary = tail[-1] if tail else done.stderr.strip()[-300:]
    skipped = re.search(r"\d+ skipped", summary)
    # pytest: 0 all passed, 1 some failed; anything else means the tests did not run
    verdict = None if done.returncode not in (0, 1) else False if done.returncode else None if skipped else True
    return verdict, summary, {"exit": done.returncode, "tail": tail}


# ----- runner -----
def every_row():
    ids = re.findall(r"^\| ([A-D]\d+) \|", (ROOT / "commissioning/FAT.md").read_text(encoding="utf-8"), re.M)
    return list(dict.fromkeys(ids))


def guard(fn):
    try:
        return fn()
    except NotMeasured as error:
        return None, f"not measured: {error}", {}
    except Exception as error:      # a script or link problem is not a machine result
        return None, f"not measured: {error!r}", {}


def run(fresh, wanted, db_path, clock=None, repeat=1, record=lambda *row: None):
    """Measures the wanted rows and returns {row: (pass, actual, data)}, calling record(row, result) as they finish."""
    results = {}

    def save(name, result):
        if name in wanted:
            results[name] = result
            record(name, result)

    def one(name, fn):
        if name in wanted:
            save(name, guard(fn))

    for name, reason in BLANK.items():
        save(name, (None, reason, {}))
    one("A4", a4)
    if fresh is None:
        return results
    if wanted & {f"B{n}" for n in range(1, 8)}:
        try:
            session = section_b_start(fresh)
        except Exception as error:
            session, why = {}, repr(error)
            for n in range(1, 8):
                save(f"B{n}", (None, f"not measured: {why}", {}))
        for name, fn in session.items():     # earlier rows are the set-up of later ones, so all of them run
            save(name, guard(fn))
    for name, fn in (("B8", b8), ("B9", b9), ("B10", b10)):
        one(name, lambda: fn(fresh))
    cs = wanted & {*C_ROWS, "C14"}
    if cs:
        alarms = json.loads((ROOT / "alarms.json").read_text(encoding="utf-8"))
        for name, result in c_rows(fresh, alarms, repeat, cs).items():
            save(name, result)
    one("C13", lambda: c13(fresh))
    one("D1", lambda: d1(fresh))
    if wanted & {"D6", "D7"}:
        both = guard(lambda: d6_d7(fresh, db_path, clock))
        for name in ("D6", "D7"):
            save(name, both[name] if isinstance(both, dict) else both)
    return results


def local_factory(so, folder):
    """A cold PLC each time: a new copy of the library has its own memory."""
    count = [0]
    def fresh():
        count[0] += 1
        copy = Path(folder) / f"cell{count[0]}.so"
        shutil.copy(so, copy)
        return LocalPlc(copy, ROOT / "plc/types.st")
    return fresh


def twincat_factory():
    from tc_drill import TwinCatPlc     # needs pyads, only on the TwinCAT machine
    plc = TwinCatPlc(ROOT / "plc/types.st")

    def fresh():
        plc.reset()
        return plc
    return fresh


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--so", type=Path, help="rehearse on the PC test build; not FAT evidence")
    parser.add_argument("--out", type=Path, help=f"default {OUT.relative_to(ROOT)}")
    parser.add_argument("--only", help="rows, for example B1,C4")
    parser.add_argument("--repeat", type=int, default=1, help="runs of each fault; C14 needs 10")
    args = parser.parse_args(argv)
    if args.so and not args.out:
        parser.error("--so needs --out, so a rehearsal cannot end up in the FAT results")
    if args.so and argv is None and str(STD) not in os.environ.get("LD_LIBRARY_PATH", ""):
        # the loader reads the path only at start: run again with the RuSTy runtime on it, as drill.py does for its workers
        env = {**os.environ, "LD_LIBRARY_PATH": str(STD)}
        return subprocess.call([sys.executable, __file__, *sys.argv[1:]], env=env)
    out = args.out or OUT
    wanted = set(args.only.split(",")) if args.only else set(every_row())
    unknown = wanted - set(every_row())
    if unknown:
        parser.error(f"not in FAT.md: {', '.join(sorted(unknown))}")
    out.parent.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        fresh, clock, target = None, None, "PC tests"
        if wanted - set(BLANK) - {"A4"}:
            if args.so:
                fresh, target = local_factory(args.so.resolve(), folder), "PC build"
            else:
                fresh, clock, target = twincat_factory(), (time.monotonic, time.time), "TwinCAT"

        def record(name, result):
            ok, actual, data = result
            row = {"run": stamp, "row": name, "pass": ok, "actual": actual, "target": target,
                   "date": time.strftime("%Y-%m-%d"), "time": time.strftime("%H:%M:%S"),
                   # of the files beside this script; the PLC does not report which program it runs
                   "files_sha256": {f: hashlib.sha256((ROOT / f).read_bytes()).hexdigest()[:12]
                                    for f in ("plc/control.st", "plc/sim.st", "plc/types.st", "alarms.json")},
                   "evidence": data}
            with out.open("a", encoding="utf-8") as f:
                f.write(json.dumps(row, default=str) + "\n")
            print(f"{name:4} {'blank' if ok is None else 'PASS' if ok else 'FAIL':6}{actual}", flush=True)

        results = run(fresh, wanted, out.parent / f"fat_{stamp}.db", clock, args.repeat, record)
        if fresh:
            guard(fresh)     # leave the machine cold, with nothing broken or held
    passed = [r[0] for r in results.values()]
    print(f"{passed.count(True)} passed, {passed.count(False)} failed, {passed.count(None)} blank. Saved in {out}")
    return 1 if False in passed else 0


if __name__ == "__main__":
    sys.exit(main())
