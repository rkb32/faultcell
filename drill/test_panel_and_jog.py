"""Jog that loses its release, and the lamps an operator sees. Run in Linux/WSL: python3 -m pytest -q test_panel_and_jog.py"""
import pytest

from drill import ROOT, START_UP
from test_drill import build
from test_robot import SCAN, fresh, machine, so  # noqa: F401  (so is a fixture)


def speed(plc):
    return abs(plc.read("AxisSts.rVel"))


def hold(plc, seconds, beat=True, tag="Hmi.xJogPos"):
    """Hold a jog button. The bit is written once, as a screen does. Returns the distance moved."""
    start = plc.read("AxisSts.rPos")
    plc.write(tag, True)
    for i in range(round(seconds / SCAN)):
        if beat and i % 20 == 0:
            plc.write("Hmi.nJogBeat", plc.read("Hmi.nJogBeat") + 1)
        plc.run(SCAN)
    return abs(plc.read("AxisSts.rPos") - start)


def lost_release(so, cut):
    """The button is held, `cut` stops the machine, the release never arrives, then only the safety relay is reset."""
    plc, op = machine(so, START_UP[:4])
    moved = hold(plc, 1.0)
    plc.write(cut, True)
    for _ in range(100):                        # the screen is alive and still counting
        plc.write("Hmi.nJogBeat", plc.read("Hmi.nJogBeat") + 1)
        plc.run(SCAN)
    plc.write(cut, False)
    before = plc.read("AxisSts.rPos")
    plc.write("Sim.xRelayResetBtn", True)
    plc.run(0.2)
    plc.write("Sim.xRelayResetBtn", False)
    worst = 0.0
    for _ in range(200):
        plc.write("Hmi.nJogBeat", plc.read("Hmi.nJogBeat") + 1)
        plc.run(SCAN)
        worst = max(worst, speed(plc))
    crept, seen = abs(plc.read("AxisSts.rPos") - before), plc.read("Mon.xViolation")
    return moved, worst, crept, seen, hold(plc, 1.0)


def lost_release_estop(so): return lost_release(so, "Sim.xEStopPressed")
def lost_release_gate(so): return lost_release(so, "Sim.xGateOpen")


@pytest.mark.parametrize("case", [lost_release_estop, lost_release_gate])
def test_safety_reset_never_moves_a_held_jog(so, case):
    moved, worst, crept, seen, again = fresh(case, so)
    assert moved > 40 and again > 40            # jog itself works, before and after
    assert worst < 0.5 and crept < 0.01 and not seen


def dead_screen(so):
    plc, _ = machine(so, START_UP[:4])
    alive = hold(plc, 1.0)
    silent = hold(plc, 2.0, beat=False)         # same press, the counter stops
    return alive, silent, speed(plc), plc.read("Hmi.xJogPos"), plc.read("Mon.xViolation")


def test_jog_stops_when_the_screen_dies(so):
    alive, silent, end, bit, seen = fresh(dead_screen, so)
    assert alive > 40 and silent < 0.75 * 50 and end < 0.5 and not bit and not seen


def endless_press(so):
    plc, _ = machine(so, START_UP[:4])
    moved = hold(plc, 8.0)
    return moved, speed(plc), hold(plc, 1.0)


def test_one_press_is_limited(so):
    moved, end, again = fresh(endless_press, so)
    assert 200 < moved < 5.3 * 50 and end < 0.5 and again > 40


def test_monitor_sees_the_old_jog_bug(tmp_path):
    """Without the new code a safety reset moved the axis, and the monitor said nothing. Now it must."""
    old = "IF NOT xJogArmed THEN Hmi.xJogPos := FALSE; Hmi.xJogNeg := FALSE; END_IF\n"
    for path in (ROOT / "plc").glob("*.st"):
        text = path.read_text(encoding="utf-8")
        if path.name == "control.st":
            assert text.count(old) == 1
            text = text.replace(old, "")
        (tmp_path / path.name).write_text(text, encoding="utf-8")
    _, worst, _, seen, _ = fresh(lost_release_estop, str(build(tmp_path, tmp_path / "bad.so")))
    assert worst > 40 and seen


def lights(so):
    plc, op = machine(so, ())
    names = ("xRed", "xAmber", "xGreen", "xHorn", "xResetLamp")

    def on():
        plc.run(0.1)
        return "".join(n[1] for n in names if plc.read(f"Light.{n}"))
    rows = [("power up", on())]
    for step in START_UP:
        op.do(step)
        rows.append((step, on()))
    plc.write("Sim.xEStopPressed", True)
    rows.append(("e-stop", on()))
    for step in ("RELEASE_ESTOP", "PRESS_RELAY_RESET", "HMI_CLEAR"):
        op.do(step)
        rows.append((step, on()))
    plc.write("Sim.xRelayResetBtn", True)
    plc.run(3.5)
    rows.append(("reset held 3.5 s", on()))
    return rows


def test_lamps_tell_the_operator_the_right_thing(so):
    """R red, A amber, G green, H horn, the last R = reset lamp."""
    assert fresh(lights, so) == [
        ("power up", "RAR"), ("PRESS_RELAY_RESET", ""), ("HMI_CLEAR", ""), ("HMI_ROBOT_RESET", ""), ("HMI_ROBOT_HOME", ""),
        ("HMI_HOME", ""), ("HMI_RESET", "A"), ("HMI_START", "G"),
        ("e-stop", "RH"), ("RELEASE_ESTOP", "RAHR"), ("PRESS_RELAY_RESET", "RH"), ("HMI_CLEAR", ""),
        ("reset held 3.5 s", "A")]
