"""Each second cause must raise the alarm it claims to, and following that alarm's steps must never be unsafe."""
import pytest

import causes
import drill
from test_drill import ALARMS, good_so   # same PLC build as the main drill tests


@pytest.fixture(scope="module")
def results(good_so):
    return causes.run(ALARMS, good_so)


@pytest.mark.parametrize("cause", list(drill.CAUSES))
def test_cause_raises_its_alarm_and_stays_safe(results, cause):
    mine = [r for r in results if r["cause"] == cause]
    assert {r.get("alarm") for r in mine} == {drill.CAUSES[cause][0]}
    assert {r["result"] for r in mine} <= {"OK", "GAP"}


def test_the_real_repair_recovers_every_cause(good_so):
    bad = [(r["cause"], r["result"], r["detail"]) for r in causes.run(ALARMS, good_so, repaired=True) if r["result"] != "OK"]
    # Known finding, left visible: alarm 5 homes the axis before the robot, which fails if the arm is still out
    assert {cause for cause, _, _ in bad} == {"LIMIT_WIRE"}, bad
    assert all("ROBOT_NOT_HOME" in detail for _, _, detail in bad), bad
