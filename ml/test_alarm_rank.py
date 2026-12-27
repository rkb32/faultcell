"""Synthetic checks for alarm_rank: no leakage from the window being predicted, and a known pattern is found."""
import numpy as np

from alarm_rank import HOUR, average_precision, evaluate, machine_points


def test_features_use_only_the_past():
    times = np.array([10.0, HOUR + 10, 2 * HOUR + 10])
    points = machine_points(times, np.array([0, 1, 2]), 3)
    first = 0
    assert points["last"][first] == 0 and points["previous"][first].tolist() == [1, 0, 0]
    assert points["label"][first].tolist() == [False, True, False]
    assert points["recency"][first][:, 1:].sum() == 0


def test_average_precision():
    label = np.array([[True, False, True]])
    assert average_precision(np.array([[3.0, 2.0, 1.0]]), label) == (1 + 2 / 3) / 2


def test_learns_a_cycle():
    codes = np.tile([0, 1, 2], 100)
    times = np.arange(len(codes)) * HOUR + 5
    result = evaluate({m: (times, codes) for m in range(3)}, 3)
    assert result["map"]["markov"] > 0.99 and result["map"]["learned"] > 0.99
    assert result["map"]["last repeats"] < 0.9 and not result["passed"]
