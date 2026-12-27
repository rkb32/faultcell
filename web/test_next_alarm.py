import pytest

import next_alarm
import server

LOG = """timestamp,alarm,serial
2027-01-01 10:00:00,7,A
2027-01-01 10:00:05,9,B
2027-01-01 10:01:00,2,A
2027-01-01 10:02:00,7,A
2027-01-01 10:03:00,2,A
2027-01-01 10:04:00,7,A
2027-01-01 10:05:00,4,A
2027-01-01 10:06:00,7,A
"""


def test_counts_stay_within_one_machine():
    logs, last = next_alarm.parse(LOG)
    assert last == "7"
    assert next_alarm.following(logs, "7") == (3, [("2", 2), ("4", 1)])
    assert next_alarm.following(logs, "9") == (0, [])


def test_rows_are_put_in_time_order_and_only_five_shown():
    rows = [f"2027-01-01 10:{i:02d}:00,{code}" for i, code in enumerate("x a x b x c x d x e x f x f".split())]
    logs, last = next_alarm.parse("timestamp,alarm\n" + "\n".join(reversed(rows)))
    total, ranked = next_alarm.following(logs, "x")
    assert last == "f" and total == 7 and len(ranked) == 5 and ranked[0] == ("f", 2)


@pytest.mark.parametrize("text", ["", "a,b\n1,2", "timestamp,alarm\n", "timestamp,alarm\nyesterday,3",
                                  "timestamp,alarm\n2027-01-01 10:00:00",
                                  "timestamp,alarm\n2027-01-01 10:00:00,1\n2027-01-01 10:00:00+00:00,2"])
def test_bad_logs_say_why(text):
    with pytest.raises(ValueError):
        next_alarm.parse(text)


def test_page_shows_counts_warns_and_escapes():
    out = server.next_html(LOG, "")
    assert "2 of 3 times (67%)" in out and "Only 3 past cases" in out
    assert "<script>" not in server.next_html(LOG, "<script>")
    assert "Cannot count" in server.next_html("nonsense", "")
