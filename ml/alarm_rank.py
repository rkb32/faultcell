"""Rank which alarm codes a packaging machine will raise in the next hour.

Data: Tosato et al., "Alarm logs of industrial packaging machines", CC BY 4.0 (not included).
Only raw/alarms.csv (timestamp, alarm, serial) is read.

    python -I ml/alarm_rank.py path/to/alarms.csv

RULES, written before any test result was seen. One run, no retuning.
- Decision points: every full hour, per machine, with at least one alarm in the 24 h before and
  at least one in the hour after. So the question is "given something happens, what?", not "when".
- Split by time, per machine: first 70 % of its decision points train, the rest test. Frequencies,
  transitions, the recency time constant and the model weights come from train points only.
- Baselines: most frequent per machine; last alarm repeats (then frequency); Markov (share of
  train windows holding c after last alarm a, smoothed toward frequency); recency-weighted counts
  (time constant 1 h, 6 h, 24 h or 7 d, picked on train).
- Learned: logistic regression (numpy; scikit-learn is not installed) over one row per
  (point, code), pooled over machines, L2 = 1.
- Metric: average precision of the ranked codes against the codes seen in the next hour, averaged
  over a machine's test points, then over machines (each machine counts once).
- Pass: learned minus the best baseline (best on test, which favours the baseline) is at least
  0.02, and the 95 % bootstrap interval over machines is above 0.
- Secondary, descriptive only: share of test points where the top 5 holds a code that did occur.
Limit: the split is per machine, so pooled training can use another machine's later calendar dates.
"""
import sys

import numpy as np
from scipy.optimize import minimize

HOUR = 3600.0
TAUS = (HOUR, 6 * HOUR, 24 * HOUR, 168 * HOUR)
MARGIN = 0.02


def machine_points(times, codes, n_codes):
    """Decision points of one machine. times: seconds, sorted. Features use alarms before t only."""
    state = np.zeros((len(TAUS), n_codes))
    seen = np.full(n_codes, -np.inf)
    taus = np.array(TAUS)[:, None]
    now, i, out = times[0], 0, []
    for t in np.arange(np.ceil(times[0] / HOUR), np.floor(times[-1] / HOUR) + 1) * HOUR:
        j = np.searchsorted(times, t, side="left")
        k = np.searchsorted(times, t + HOUR, side="left")
        while i < j:
            state *= np.exp(-(times[i] - now) / taus)
            now = times[i]
            state[:, codes[i]] += 1
            seen[codes[i]] = now
            i += 1
        if j == 0 or k == j or t - times[j - 1] > 24 * HOUR:
            continue
        previous = np.bincount(codes[np.searchsorted(times, t - HOUR):j], minlength=n_codes)
        label = np.zeros(n_codes, bool)
        label[codes[j:k]] = True
        out.append((state * np.exp(-(t - now) / taus), t - seen, previous, codes[j - 1], label))
    if not out:
        return None
    recency, age, previous, last, label = (np.array(x) for x in zip(*out))
    return dict(recency=recency, age=age, previous=previous, last=last, label=label)


def average_precision(scores, label):
    """Mean over points. scores, label: (points, codes); ties go to the lower code."""
    hit = np.take_along_axis(label, np.argsort(-scores, axis=1, kind="stable"), axis=1)
    precision = np.cumsum(hit, axis=1) / np.arange(1, hit.shape[1] + 1)
    return float(np.mean((precision * hit).sum(1) / hit.sum(1)))


def top5(scores, label):
    order = np.argsort(-scores, axis=1, kind="stable")[:, :5]
    return float(np.mean(np.take_along_axis(label, order, axis=1).any(1)))


def prepare(points):
    """Split one machine by time and fit its counting baselines on the train part."""
    cut = int(0.7 * len(points["last"]))
    train = {k: v[:cut] for k, v in points.items()}
    test = {k: v[cut:] for k, v in points.items()}
    y = train["label"].astype(float)
    freq = y.mean(0)
    after = np.zeros((len(freq), len(freq)))
    np.add.at(after, train["last"], y)
    count = np.bincount(train["last"], minlength=len(freq))
    markov = (after + 5 * freq) / (count + 5)[:, None]
    # codes never seen in this machine's train windows are not rows for the model
    return train, test, freq, markov, np.flatnonzero(freq > 0)


def baselines(part, freq, markov, tau):
    n = len(part["last"])
    repeat = np.tile(1e-3 * freq, (n, 1))
    repeat[np.arange(n), part["last"]] += 1
    return {
        "most frequent": np.tile(freq, (n, 1)),
        "last repeats": repeat,
        "markov": markov[part["last"]],
        "recency": part["recency"][:, tau] + 1e-9 * freq,
    }


def features(part, freq, markov, known):
    n, c = len(part["last"]), len(known)
    cols = [
        np.broadcast_to(freq[known], (n, c)),
        markov[part["last"]][:, known],
        *(np.log1p(part["recency"][:, i][:, known]) for i in range(len(TAUS))),
        np.log1p(np.minimum(part["age"][:, known], 1e8) / HOUR),
        np.log1p(part["previous"][:, known]),
        part["last"][:, None] == known,
        np.broadcast_to(np.log1p(part["previous"].sum(1))[:, None], (n, c)),
    ]
    return np.stack([x.astype(np.float32) for x in cols], axis=2).reshape(n * c, len(cols))


def fit_logistic(x, y, l2=1.0):
    mean, std = x.mean(0), x.std(0) + 1e-9
    z = np.hstack([(x - mean) / std, np.ones((len(x), 1), np.float32)])

    def loss(w):
        s = z @ w.astype(np.float32)
        p = 1 / (1 + np.exp(-s))
        value = np.sum(np.logaddexp(0, s) - y * s, dtype=np.float64) + 0.5 * l2 * w[:-1] @ w[:-1]
        grad = (z.T @ (p - y)).astype(np.float64)
        grad[:-1] += l2 * w[:-1]
        return value / len(y), grad / len(y)

    w = minimize(loss, np.zeros(z.shape[1]), jac=True, method="L-BFGS-B",
                 options={"maxiter": 500}).x
    return lambda new: ((new - mean) / std) @ w[:-1] + w[-1]


def evaluate(logs, n_codes, seed=0):
    """logs: {machine: (times in seconds, sorted; code indices)}."""
    machines = {}
    for name, (times, codes) in logs.items():
        points = machine_points(times, codes, n_codes)
        if points and len(points["last"]) >= 10:
            machines[name] = prepare(points)

    train_ap = [np.mean([average_precision(baselines(m[0], m[2], m[3], t)["recency"], m[0]["label"])
                         for m in machines.values()]) for t in range(len(TAUS))]
    tau = int(np.argmax(train_ap))

    x = np.vstack([features(tr, f, mk, known) for tr, _, f, mk, known in machines.values()])
    y = np.concatenate([tr["label"][:, known].ravel() for tr, _, _, _, known in machines.values()])
    model = fit_logistic(x, y.astype(np.float32))
    del x, y

    ap, hit, points = {}, {}, 0
    for _, test, freq, markov, known in machines.values():
        methods = baselines(test, freq, markov, tau)
        learned = np.full(test["label"].shape, -np.inf)
        learned[:, known] = model(features(test, freq, markov, known)).reshape(len(learned), len(known))
        methods["learned"] = learned
        points += len(learned)
        for method, scores in methods.items():
            ap.setdefault(method, []).append(average_precision(scores, test["label"]))
            hit.setdefault(method, []).append(top5(scores, test["label"]))

    mean = {m: float(np.mean(v)) for m, v in ap.items()}
    best = max((m for m in mean if m != "learned"), key=mean.get)
    diff = np.subtract(ap["learned"], ap[best])
    rng = np.random.default_rng(seed)
    boot = diff[rng.integers(0, len(diff), (10000, len(diff)))].mean(1)
    low, high = np.percentile(boot, [2.5, 97.5])
    return dict(machines=len(machines), test_points=points, tau_hours=TAUS[tau] / HOUR,
                map=mean, top5={m: float(np.mean(v)) for m, v in hit.items()},
                best_baseline=best, diff=float(diff.mean()), ci=(float(low), float(high)),
                wins=int((diff > 0).sum()), passed=bool(diff.mean() >= MARGIN and low > 0))


def main(path):
    raw = np.loadtxt(path, delimiter=",", skiprows=1, dtype=str)
    times = raw[:, 0].astype("datetime64[ms]").astype(np.int64) / 1000.0
    codes, index = np.unique(raw[:, 1].astype(int), return_inverse=True)
    serial = raw[:, 2].astype(int)
    logs = {}
    for s in np.unique(serial):
        rows = np.flatnonzero(serial == s)
        rows = rows[np.argsort(times[rows], kind="stable")]
        logs[int(s)] = (times[rows], index[rows])
    r = evaluate(logs, len(codes))
    print(f"{r['machines']} machines, {r['test_points']} test hours, recency tau {r['tau_hours']:g} h")
    for method, value in sorted(r["map"].items(), key=lambda kv: -kv[1]):
        print(f"  {method:14s} MAP {value:.4f}   top-5 hit {r['top5'][method]:.3f}")
    print(f"learned - {r['best_baseline']}: {r['diff']:+.4f}, 95 % CI [{r['ci'][0]:+.4f}, {r['ci'][1]:+.4f}], "
          f"better on {r['wins']}/{r['machines']} machines: {'PASS' if r['passed'] else 'FAIL'}")


if __name__ == "__main__":
    main(sys.argv[1])
