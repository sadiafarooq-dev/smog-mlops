"""Train many models for one city IN PARALLEL and keep the best one.

    python -m smog.train --city lahore --workers 4
"""
import os

# One thread per model, so the only parallelism is the one we control/measure.
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[_v] = "1"

import argparse
import json
import time
import warnings
from datetime import datetime, timezone
from pathlib import Path

import joblib
from joblib import Parallel, delayed
from sklearn.compose import TransformedTargetRegressor
from sklearn.ensemble import (ExtraTreesRegressor,
                              HistGradientBoostingRegressor,
                              RandomForestRegressor)
from sklearn.exceptions import ConvergenceWarning
from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error, root_mean_squared_error
from sklearn.neural_network import MLPRegressor
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from smog.calibrate import calibrate
from smog.config import CITIES, HORIZON, MIN_IMPROVEMENT, TARGET
from smog.data import download, fake_data, make_dataset


def candidates():
    """Every model setting we want to try. Each one is a separate task.

    Slow models come first. If a slow one started last, the other workers
    would sit idle waiting for it ("load imbalance").
    """
    models = {}
    for leaf in (5, 20):
        models[f"forest_leaf{leaf}"] = RandomForestRegressor(
            n_estimators=50, min_samples_leaf=leaf, max_features=0.3,
            n_jobs=1, random_state=0)
    for alpha in (0.001, 1.0):
        net = MLPRegressor(hidden_layer_sizes=(64, 32), alpha=alpha, max_iter=25, random_state=0)
        models[f"neuralnet_a{alpha:g}"] = TransformedTargetRegressor(
            make_pipeline(StandardScaler(), net), transformer=StandardScaler())
    for leaves in (31, 15, 7):
        for rate in (0.02, 0.05, 0.1):
            models[f"boosting_lr{rate}_leaves{leaves}"] = HistGradientBoostingRegressor(
                learning_rate=rate, max_leaf_nodes=leaves, max_iter=250,
                l2_regularization=1.0, early_stopping=False, random_state=0)
    for leaf in (5, 20):
        models[f"extratrees_leaf{leaf}"] = ExtraTreesRegressor(
            n_estimators=80, min_samples_leaf=leaf, max_features=0.5,
            n_jobs=1, random_state=0)
    for alpha in (1.0, 100.0, 1000.0):
        models[f"ridge_a{alpha:g}"] = make_pipeline(StandardScaler(), Ridge(alpha=alpha))
    return models


def split_by_time(X, y):
    """Oldest 70% train, next 15% validation, newest 15% test.

    A gap of HORIZON hours between parts stops future answers leaking back.
    """
    a, b = int(len(X) * 0.70), int(len(X) * 0.85)
    parts = (slice(0, a - HORIZON), slice(a, b - HORIZON), slice(b, None))
    return [(X.iloc[p], y.iloc[p]) for p in parts]


def scores(y, pred):
    return {"rmse": round(float(root_mean_squared_error(y, pred)), 3),
            "mae": round(float(mean_absolute_error(y, pred)), 3)}


def _fit(model, X, y):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", ConvergenceWarning)
        return model.fit(X, y)


def _fit_one(name, model, X, y, X_val, y_val):
    start = time.perf_counter()
    _fit(model, X, y)
    return {"model": name, "seconds": round(time.perf_counter() - start, 2),
            **scores(y_val, model.predict(X_val))}


def search(X, y, X_val, y_val, workers):
    """THE PARALLEL PART: `workers` processes share the list of models."""
    start = time.perf_counter()
    results = Parallel(n_jobs=workers, backend="loky", batch_size=1)(
        delayed(_fit_one)(name, m, X, y, X_val, y_val)
        for name, m in candidates().items())
    return sorted(results, key=lambda r: r["rmse"]), time.perf_counter() - start


def _hourly(residuals):
    """Keep gaps as gaps, so that "one hour later" is always exactly one hour."""
    return residuals.asfreq("h").to_numpy()


def decide(new, baseline, champion):
    """THE QUALITY GATE: should the new model go live? (numbers are test RMSE)"""
    if new >= baseline:
        return False, "new model does not beat the simple baseline"
    if champion is None:
        return True, "first model for this city"
    if new < champion * (1 - MIN_IMPROVEMENT):
        return True, "new model is better than the live one"
    return False, "live model is still as good or better"


def score_champion(folder, Xte, yte):
    """Test the model that is live today on the same newest data."""
    path = Path(folder or "") / "model.joblib"
    if not folder or not path.exists():
        return None
    try:
        old = joblib.load(path)
        return scores(yte, old["test_model"].predict(Xte[old["features"]]))
    except Exception as e:
        print(f"::warning::Could not use the old model, so it will be replaced: {e}")
        return None


def train_city(city, df, workers, out="artifacts", champion_dir=None):
    X, y = make_dataset(df)
    (Xtr, ytr), (Xva, yva), (Xte, yte) = split_by_time(X, y)
    results, seconds = search(Xtr, ytr, Xva, yva, workers)

    # Refit the winner on train + validation, then test ONCE on unseen data.
    name = results[0]["model"]
    cut = int(len(X) * 0.85) - HORIZON
    best = _fit(candidates()[name], X.iloc[:cut], y.iloc[:cut])
    new = scores(yte, best.predict(Xte))
    baseline = scores(yte, Xte[TARGET])  # "tomorrow will be the same as now"

    # Did tomorrow's weather forecast help? Same model, without those columns.
    plain = [c for c in X if not c.startswith("tomorrow_")]
    without = None
    if len(plain) < X.shape[1]:
        m = _fit(candidates()[name], X[plain].iloc[:cut], y.iloc[:cut])
        without = scores(yte, m.predict(Xte[plain]))

    # How should the newest reading correct the next few hours?
    early = _fit(candidates()[name], Xtr, ytr)
    calibration = calibrate(_hourly(yva - early.predict(Xva)), _hourly(yte - best.predict(Xte)))

    champion = score_champion(champion_dir, Xte, yte)
    promoted, reason = decide(new["rmse"], baseline["rmse"],
                              champion["rmse"] if champion else None)
    report = {
        "city": city, "best_model": name,
        "test": new, "baseline_test": baseline, "champion_test": champion,
        "test_without_forecast": without,
        "calibration": calibration,
        "beats_baseline": new["rmse"] < baseline["rmse"],
        "promoted": promoted, "reason": reason,
        "workers": workers, "search_seconds": round(seconds, 2),
        "rows": len(X), "data_from": str(X.index[0]), "data_to": str(X.index[-1]),
        "trained_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "all_models": results,
    }
    folder = Path(out) / city
    folder.mkdir(parents=True, exist_ok=True)
    # "model" learned from ALL data and makes the live predictions.
    # "test_model" never saw the test period, so it is used for fair comparisons.
    live = _fit(candidates()[name], X, y)
    joblib.dump({"model": live, "test_model": best, "features": list(X.columns),
                 "city": city, "model_name": name, "trained_at": report["trained_at"]},
                folder / "model.joblib", compress=3)
    (folder / "metrics.json").write_text(json.dumps(report, indent=2))
    return report


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--city", required=True, choices=sorted(CITIES))
    p.add_argument("--workers", type=int, default=os.cpu_count())
    p.add_argument("--champion", help="folder with the model that is live today")
    p.add_argument("--fake", action="store_true", help="made-up data, for testing only")
    a = p.parse_args()
    data = fake_data() if a.fake else download(a.city)
    r = train_city(a.city, data, a.workers, champion_dir=a.champion)
    print(json.dumps({k: v for k, v in r.items() if k != "all_models"}, indent=2))
    if not a.fake or os.environ.get("MLFLOW_TRACKING_URI"):
        from smog.track import log_report
        log_report(r)
