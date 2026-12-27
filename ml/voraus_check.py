"""Does a learned model of motor current catch robot faults that simple limits miss?

Usage: python voraus_check.py voraus-ad-dataset-100hz.parquet [--check]
--check looks only at normal training runs (to debug the code). Without it the test runs are scored.
Data: voraus-AD (Brockmann et al.), CC BY-NC-SA 4.0, not stored in this repository. Real six-axis robot, faults staged.

Rules fixed before any test result was seen:
  * alarm limit per method = 99th percentile of its score on normal runs held out from training (every 5th)
  * the learned model passes only if, on added friction and added weight, it catches at least 15 points more
    than the BEST simple method, the 95 % bootstrap interval of that gap is above zero, and it raises false
    alarms on at most 3 % of normal test runs
"""
import sys

import numpy as np
import pandas as pd
from sklearn.neural_network import MLPRegressor
from sklearn.preprocessing import StandardScaler

AXES = range(1, 7)
CURRENT = [f"motor_iq_{i}" for i in AXES]
TARGET = [f"target_{kind}_{i}" for kind in ("position", "velocity", "acceleration") for i in AXES]
TORQUE = [f"computed_torque_{i}" for i in AXES]   # the robot controller's own physics estimate
TRAIN_SETTING = 72                                # "PRE_A" in the authors' loader
FRICTION, WEIGHT = 0, 1
WINDOW = 50                                       # 0.5 s of smoothing


def smooth(values):
    return pd.DataFrame(values).rolling(WINDOW, min_periods=1).mean().to_numpy()


def peak(error, scale):
    """Largest smoothed error of a run, in units of normal error, over all axes."""
    return float(np.abs(smooth(error / scale)).max())


def cusum(error, scale):
    """Two-sided running sum of small, lasting errors."""
    z, high, low, worst = error / scale, np.zeros(6), np.zeros(6), 0.0
    for row in z:
        high = np.maximum(0.0, high + row - 1.0)
        low = np.maximum(0.0, low - row - 1.0)
        worst = max(worst, high.max(), low.max())
    return float(worst)


def physics_inputs(run):
    """Current needed = torque estimate + acceleration + speed + friction direction + gravity, per axis."""
    pos, vel, acc = (run[TARGET[k:k + 6]].to_numpy() for k in (0, 6, 12))
    torque = run[TORQUE].to_numpy()
    return [np.column_stack([torque[:, a], acc[:, a], vel[:, a], np.sign(vel[:, a]),
                             np.sin(pos[:, a]), np.cos(pos[:, a]), np.ones(len(run))]) for a in range(6)]


def main():
    path, check = sys.argv[1], "--check" in sys.argv
    meta = ["sample", "anomaly", "category", "setting", "action", "time"]
    data = pd.read_parquet(path, columns=meta + CURRENT + TARGET + TORQUE)
    data[CURRENT + TARGET + TORQUE] = data[CURRENT + TARGET + TORQUE].astype("float32")
    runs = {key: run for key, run in data.groupby("sample", sort=True)}
    del data
    train = [k for k, r in runs.items() if r["setting"].iat[0] == TRAIN_SETTING]
    assert not any(runs[k]["anomaly"].iat[0] for k in train), "a faulty run is in the training set"
    held = train[::5]
    fit = [k for k in train if k not in set(held)]
    test = [] if check else [k for k in runs if runs[k]["setting"].iat[0] != TRAIN_SETTING]
    print(f"fit {len(fit)}, limit-setting {len(held)}, test {len(test)} runs", flush=True)
    fit_rows = pd.concat([runs[k] for k in fit])

    # 1. one fixed current limit per axis
    top = np.abs(fit_rows[CURRENT].to_numpy()).max(axis=0)

    # 2. a limit that depends on the program step and the time inside it
    def step_time(run):
        return run.assign(tick=run.groupby("action").cumcount())
    stepped = pd.concat([step_time(runs[k]) for k in fit]).groupby(["action", "tick"])[CURRENT]
    mean, spread = stepped.mean(), stepped.std()
    floor = fit_rows[CURRENT].std().to_numpy() * 0.05
    overall_mean, overall_std = fit_rows[CURRENT].mean().to_numpy(), fit_rows[CURRENT].std().to_numpy()

    def envelope(run):
        index = pd.MultiIndex.from_frame(step_time(run)[["action", "tick"]])
        m, s = mean.reindex(index).to_numpy(), spread.reindex(index).to_numpy()
        m = np.where(np.isnan(m), overall_mean, m)        # longer than any training run
        s = np.where(np.isnan(s), overall_std, s)
        return float(np.abs(smooth((run[CURRENT].to_numpy() - m) / np.maximum(s, floor))).max())

    # 3. physics regression, then 4. learned model; same scoring so that only the model differs
    inputs = [np.concatenate(parts) for parts in zip(*(physics_inputs(runs[k]) for k in fit))]
    weights = [np.linalg.lstsq(inputs[a], fit_rows[CURRENT[a]].to_numpy(), rcond=None)[0] for a in range(6)]
    del inputs

    def physics_error(run):
        parts = physics_inputs(run)
        return run[CURRENT].to_numpy() - np.column_stack([parts[a] @ weights[a] for a in range(6)])

    take = np.random.default_rng(0).choice(len(fit_rows), min(300_000, len(fit_rows)), replace=False)
    x_scale, y_scale = StandardScaler(), StandardScaler()
    x = x_scale.fit_transform(fit_rows[TARGET + TORQUE].to_numpy()[take])
    y = y_scale.fit_transform(fit_rows[CURRENT].to_numpy()[take])
    model = MLPRegressor(hidden_layer_sizes=(64, 64), batch_size=512, max_iter=40, early_stopping=True, random_state=0).fit(x, y)

    def learned_error(run):
        guess = y_scale.inverse_transform(model.predict(x_scale.transform(run[TARGET + TORQUE].to_numpy())))
        return run[CURRENT].to_numpy() - guess

    physics_scale = np.concatenate([physics_error(runs[k]) for k in held]).std(axis=0)
    learned_scale = np.concatenate([learned_error(runs[k]) for k in held]).std(axis=0)
    print("normal error per axis, physics:", np.round(physics_scale, 3))
    print("normal error per axis, learned:", np.round(learned_scale, 3), flush=True)

    methods = {
        "fixed limit": lambda r: float((np.abs(smooth(r[CURRENT].to_numpy())) / top).max()),
        "limit by program step and time": envelope,
        "physics model, peak": lambda r: peak(physics_error(r), physics_scale),
        "physics model, running sum": lambda r: cusum(physics_error(r), physics_scale),
        "learned model": lambda r: peak(learned_error(r), learned_scale),
    }
    limits = {name: np.quantile([score(runs[k]) for k in held], 0.99) for name, score in methods.items()}
    if check:
        print("check only, limits:", {n: round(float(v), 2) for n, v in limits.items()})
        return
    flags = {name: np.array([score(runs[k]) > limits[name] for k in test]) for name, score in methods.items()}
    normal = np.array([not runs[k]["anomaly"].iat[0] for k in test])
    category = np.array([runs[k]["category"].iat[0] for k in test])
    friction, weight = ~normal & (category == FRICTION), ~normal & (category == WEIGHT)
    target = friction | weight
    print(f"\n{'method':32}{'false alarms':>13}{'friction':>10}{'weight':>8}{'both':>7}{'all faults':>12}")
    for name, f in flags.items():
        print(f"{name:32}{f[normal].mean():>13.1%}{f[friction].mean():>10.0%}{f[weight].mean():>8.0%}"
              f"{f[target].mean():>7.0%}{f[~normal].mean():>12.0%}")
    best = max((n for n in methods if n != "learned model"), key=lambda n: flags[n][target].mean())
    diff = flags["learned model"][target].astype(float) - flags[best][target]
    rng = np.random.default_rng(0)
    low, high = np.quantile([rng.choice(diff, len(diff)).mean() for _ in range(10_000)], [0.025, 0.975])
    alarms = flags["learned model"][normal].mean()
    passed = diff.mean() >= 0.15 and low > 0 and alarms <= 0.03
    print(f"\nfriction runs {friction.sum()}, weight runs {weight.sum()}, normal runs {normal.sum()}")
    print(f"learned minus best simple ({best}): {diff.mean():+.1%}, 95% interval {low:+.1%} to {high:+.1%}")
    print("PASS: the learned model earns its place" if passed else "FAIL: simple limits are as good")


if __name__ == "__main__":
    main()
