"""Early jam warning: the detectors on made-up samples, and one small run on the simulated PLC."""
from pathlib import Path

import pytest

import jam_warning as jw

SO = Path.home() / "faultcell-tools" / "cell.so"
HEALTHY = [(0.0043 * v, float(v)) for v in (-400, -200, 0, 200, 400)]


def test_learned_limit_sees_a_stuck_axis_at_low_speed():
    detectors = jw.learn(HEALTHY)
    low = [(1.0, 0.0)]   # 1 mm behind while standing still: less than the normal lag at full speed
    assert jw.first_over(low, detectors["learned"]) == 0
    assert jw.first_over(low, detectors["fixed"]) is None


def test_judge_separates_false_alarm_warning_and_lead():
    detector = (lambda e, v: abs(e), 1.0)
    samples = [(0.0, 0.0), (0.0, 0.0), (2.0, 0.0), (0.0, 0.0), (12.0, 0.0)]
    assert jw.judge(samples, 1, 4, detector) == (False, True, pytest.approx(0.02))
    assert jw.judge(samples, 3, 4, detector) == (True, False, None)
    assert jw.judge(samples, 1, None, detector) == (False, True, None)
    assert jw.judge(samples, 1, 2, detector) == (False, False, None)   # not before the alarm


def test_noise_is_repeatable():
    assert jw.add_noise(HEALTHY, 0.1, 3) == jw.add_noise(HEALTHY, 0.1, 3) != HEALTHY
    assert jw.add_noise(HEALTHY, 0.0, 3) == HEALTHY


@pytest.mark.skipif(not SO.exists(), reason="needs the RuSTy build (build.sh)")
def test_simulated_hard_jam_and_weak_drag():
    result = jw.in_plc_process(jw.evaluate, SO, (0.0,), (0.5,), {"hard jam": (1.0, 0.0), "drag 15%": (0.15, 0.0)})
    for detector in result[0.0].values():
        assert detector["healthy_false"] == 0
        for _, warned, lead, alarmed in detector["rows"]["hard jam"]:
            assert warned and alarmed and lead < 0.1
        for _, warned, lead, alarmed in detector["rows"]["drag 15%"]:
            assert warned and not alarmed and lead is None
