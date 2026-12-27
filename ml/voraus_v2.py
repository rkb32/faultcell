"""Second look at voraus-AD: does a temporal network of motor current beat simpler models?

Usage: python voraus_v2.py voraus-ad-dataset-100hz.parquet [--check]
--check uses normal training runs only, one fold and one epoch, to debug the code.

THIS IS A SECOND LOOK. voraus_check.py already scored these test runs once and failed. Nothing here is tuned on
a faulty run, but the choice to score whole runs was made after seeing that failure. Say so when quoting results.

Rules fixed before the run:
  * inputs: commanded motion only (target position, velocity, acceleration), last 1 s, 50 Hz. Never past or
    measured current or torque: a model that sees them learns the fault and hides it
  * score of a run: per axis, mean |error| / normal error; then the worst axis
  * limit: 99th percentile of out-of-fold scores on the 948 normal runs, five contiguous blocks
  * same settings for every run; nothing chosen on faulty runs. Three seeds, the middle one counts
  * PASS: the network catches at least 15 points more added friction and added weight faults than the best other
    method, the 95 % interval of that gap (resampled by fault variant) is above zero, false alarms at most 3 %
  * one run, no retuning
"""
import sys
import time

import numpy as np
import pandas as pd
import torch
from torch import nn

AXES = range(1, 7)
CURRENT = [f"motor_iq_{i}" for i in AXES]
MOTION = [f"target_{kind}_{i}" for kind in ("position", "velocity", "acceleration") for i in AXES]
TRAIN_SETTING, FRICTION, WEIGHT = 72, 0, 1
HISTORY, CROP, SMOOTH = 50, 256, 25      # samples at 50 Hz: 1 s of history, 0.5 s peak window
FOLDS, EPOCHS, SEEDS = 5, 30, 3


def load(path, check):
    meta = ["sample", "anomaly", "category", "setting", "action"]
    data = pd.read_parquet(path, columns=meta + CURRENT + MOTION)
    runs = []
    for key, run in data.groupby("sample", sort=True):
        first = run.iloc[0]
        if check and first["setting"] != TRAIN_SETTING:
            continue
        run = run.iloc[::2]                                  # 100 Hz -> 50 Hz
        runs.append({"sample": key, "anomaly": bool(first["anomaly"]), "category": int(first["category"]),
                     "setting": int(first["setting"]), "action": run["action"].to_numpy(),
                     "x": run[MOTION].to_numpy("float32"), "y": run[CURRENT].to_numpy("float32")})
    return runs


def history(x):
    """(time, 18) -> (time, 18 * HISTORY): now and the samples before it, the first one repeated at the start."""
    padded = np.concatenate([np.repeat(x[:1], HISTORY - 1, axis=0), x])
    return np.lib.stride_tricks.sliding_window_view(padded, HISTORY, axis=0).reshape(len(x), -1)


class Scaled:
    def __init__(self, runs):
        x, y = np.concatenate([r["x"] for r in runs]), np.concatenate([r["y"] for r in runs])
        self.xm, self.xs = x.mean(0), x.std(0) + 1e-6
        self.ym, self.ys = y.mean(0), y.std(0) + 1e-6

    def x(self, run):
        return (run["x"] - self.xm) / self.xs

    def y(self, run):
        return (run["y"] - self.ym) / self.ys


# Every method: fit(normal runs) -> function(run) giving (time, 6) error
def fixed_limit(train, seed):
    scale = Scaled(train)
    return lambda run: run["y"] / scale.ys


def step_time(train, seed):
    rows = pd.concat([pd.DataFrame(r["y"], columns=CURRENT).assign(action=r["action"]) for r in train])
    ticks = np.concatenate([pd.Series(r["action"]).groupby(r["action"]).cumcount().to_numpy() for r in train])
    grouped = rows.assign(tick=ticks).groupby(["action", "tick"])[CURRENT]
    mean, spread = grouped.mean(), grouped.std()
    all_mean, all_std = rows[CURRENT].mean().to_numpy(), rows[CURRENT].std().to_numpy()

    def error(run):
        tick = pd.Series(run["action"]).groupby(run["action"]).cumcount().to_numpy()
        index = pd.MultiIndex.from_arrays([run["action"], tick])
        m, s = mean.reindex(index).to_numpy(), spread.reindex(index).to_numpy()
        m = np.where(np.isnan(m), all_mean, m)
        s = np.where(np.isnan(s), all_std, s)
        return (run["y"] - m) / np.maximum(s, 0.05 * all_std)
    return error


def ridge(train, seed):
    scale = Scaled(train)
    size = 18 * HISTORY + 1
    xx, xy = np.zeros((size, size)), np.zeros((size, 6))
    for run in train:
        x = np.concatenate([history(scale.x(run)), np.ones((len(run["x"]), 1), "float32")], axis=1)
        xx += x.T @ x
        xy += x.T @ scale.y(run)
    weights = np.linalg.solve(xx + 10.0 * np.eye(size), xy).astype("float32")

    def error(run):
        x = np.concatenate([history(scale.x(run)), np.ones((len(run["x"]), 1), "float32")], axis=1)
        return scale.y(run) - x @ weights
    return error


def pca(train, seed):
    scale = Scaled(train)
    z = np.concatenate([np.concatenate([scale.x(r), scale.y(r)], axis=1) for r in train]).astype("float64")
    mean = z.mean(0)
    values, vectors = np.linalg.eigh(np.cov(z - mean, rowvar=False))
    order = np.argsort(values)[::-1]
    keep = int(np.searchsorted(np.cumsum(values[order]) / values.sum(), 0.95)) + 1
    basis = vectors[:, order[:keep]]

    def error(run):
        v = np.concatenate([scale.x(run), scale.y(run)], axis=1) - mean
        return (v - v @ basis @ basis.T)[:, -6:]
    return error


class Causal(nn.Module):
    def __init__(self, width=32):
        super().__init__()
        layers, inputs = [], 18
        for dilation in (1, 2, 4, 8, 16):
            layers += [nn.ConstantPad1d((2 * dilation, 0), 0.0), nn.Conv1d(inputs, width, 3, dilation=dilation), nn.GELU()]
            inputs = width
        self.net = nn.Sequential(*layers, nn.Conv1d(width, 6, 1))

    def forward(self, x):
        return self.net(x)


def network(train, seed):
    torch.manual_seed(seed)
    rng = np.random.default_rng(seed)
    scale = Scaled(train)
    x = [torch.from_numpy(np.concatenate([np.repeat(scale.x(r)[:1], HISTORY, 0), scale.x(r)]).T.copy()) for r in train]
    y = [torch.from_numpy(np.concatenate([np.repeat(scale.y(r)[:1], HISTORY, 0), scale.y(r)]).T.copy()) for r in train]
    crops = max(32, sum(len(r["x"]) for r in train) // CROP)
    chance = np.array([a.shape[1] for a in x], float)
    chance /= chance.sum()
    model = Causal()
    optimiser = torch.optim.Adam(model.parameters(), 2e-3)
    schedule = torch.optim.lr_scheduler.CosineAnnealingLR(optimiser, EPOCHS)
    for _ in range(EPOCHS):
        picks = rng.choice(len(x), crops, p=chance)
        for start in range(0, crops, 32):
            batch_x, batch_y = [], []
            for i in picks[start:start + 32]:
                offset = int(rng.integers(0, max(1, x[i].shape[1] - CROP)))
                batch_x.append(nn.functional.pad(x[i][:, offset:offset + CROP], (0, max(0, CROP - x[i].shape[1]))))
                batch_y.append(nn.functional.pad(y[i][:, offset:offset + CROP], (0, max(0, CROP - y[i].shape[1]))))
            optimiser.zero_grad()
            nn.functional.huber_loss(model(torch.stack(batch_x)), torch.stack(batch_y)).backward()
            optimiser.step()
        schedule.step()
    model.eval()

    def error(run):
        head = np.repeat(scale.x(run)[:1], HISTORY, 0)
        with torch.no_grad():
            out = model(torch.from_numpy(np.concatenate([head, scale.x(run)]).T.copy())[None])[0].T.numpy()
        return scale.y(run) - out[HISTORY:]
    return error


def mean_score(error, scale):
    return float((np.abs(error).mean(0) / scale).max())


def peak_score(error, scale):
    rolled = pd.DataFrame(error / scale).rolling(SMOOTH).mean().to_numpy()     # full windows only
    return float(np.nanmax(np.abs(rolled)))


def judge(fit, runs, train, test, seed, folds):
    """Returns {score name: (limit, scores of the test runs)} and the normal error per axis."""
    blocks = np.array_split(np.arange(len(train)), FOLDS)
    errors = {}
    for block in blocks[:folds]:
        inside = set(block.tolist())
        model = fit([runs[k] for i, k in enumerate(train) if i not in inside], seed)
        for i in block:
            errors[train[i]] = model(runs[train[i]])
    pooled = np.concatenate(list(errors.values()))
    scale = np.abs(pooled).mean(0) + 1e-9
    tested = {}
    if test:
        final = fit([runs[k] for k in train], seed)
        tested = {k: final(runs[k]) for k in test}
    result = {}
    for name, score in (("whole run", mean_score), ("worst half second", peak_score)):
        limit = float(np.quantile([score(e, scale) for e in errors.values()], 0.99))
        result[name] = (limit, np.array([score(tested[k], scale) for k in test]))
    return result, scale


def auroc(scores, faulty):
    ranks = pd.Series(scores).rank().to_numpy()
    n = faulty.sum()
    return (ranks[faulty].sum() - n * (n + 1) / 2) / (n * (~faulty).sum())


def main():
    global EPOCHS
    path, check = sys.argv[1], "--check" in sys.argv
    torch.set_num_threads(2)
    runs = load(path, check)
    train = [i for i, r in enumerate(runs) if r["setting"] == TRAIN_SETTING]
    assert not any(runs[i]["anomaly"] for i in train), "a faulty run is in the training set"
    test = [i for i, r in enumerate(runs) if r["setting"] != TRAIN_SETTING]
    if check:
        EPOCHS, test = 1, []
    print(f"train {len(train)}, test {len(test)} runs", flush=True)
    methods = [("fixed current level", fixed_limit, 1), ("limit by program step and time", step_time, 1),
               ("linear model of 1 s motion (ridge)", ridge, 1), ("PCA", pca, 1), ("temporal network", network, SEEDS)]
    faulty = np.array([runs[i]["anomaly"] for i in test], bool)
    category = np.array([runs[i]["category"] for i in test])
    variant = np.array([runs[i]["setting"] for i in test])
    friction, weight = faulty & (category == FRICTION), faulty & (category == WEIGHT)
    target = friction | weight
    flags = {}
    for name, fit, seeds in methods:
        for seed in range(1 if check else seeds):
            started = time.time()
            result, scale = judge(fit, runs, train, test, seed, 1 if check else FOLDS)
            print(f"{name} seed {seed}: {time.time() - started:.0f} s, normal error {np.round(scale, 3)}", flush=True)
            if check:
                continue
            for score_name, (limit, scores) in result.items():
                f = scores > limit
                flags.setdefault((score_name, name), []).append(f)
                print(f"  {score_name:18} false alarms {f[~faulty].mean():5.1%}  friction {f[friction].mean():4.0%}  "
                      f"weight {f[weight].mean():4.0%}  both {f[target].mean():4.0%}  all faults {f[faulty].mean():4.0%}  "
                      f"AUROC friction+weight {auroc(scores[target | ~faulty], target[target | ~faulty]):.3f}", flush=True)
    if check:
        print("check finished")
        return

    def middle(method):
        rows = sorted(flags[("whole run", method)], key=lambda f: f[target].mean())
        return rows[len(rows) // 2]

    mine = middle("temporal network")
    best = max((m[0] for m in methods if m[0] != "temporal network"), key=lambda m: middle(m)[target].mean())
    diff = mine[target].astype(float) - middle(best)[target]
    groups = [diff[variant[target] == v] for v in np.unique(variant[target])]
    rng = np.random.default_rng(0)
    draws = [np.concatenate([groups[i] for i in rng.integers(0, len(groups), len(groups))]).mean() for _ in range(10_000)]
    low, high = np.quantile(draws, [0.025, 0.975])
    alarms = mine[~faulty].mean()
    print(f"\nnetwork minus best other ({best}): {diff.mean():+.1%}, 95% interval {low:+.1%} to {high:+.1%}, "
          f"{len(groups)} fault variants, false alarms {alarms:.1%}")
    print("PASS" if diff.mean() >= 0.15 and low > 0 and alarms <= 0.03 else "FAIL")


if __name__ == "__main__":
    main()
