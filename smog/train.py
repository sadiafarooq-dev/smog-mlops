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
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
from joblib import Parallel, delayed
from sklearn.ensemble import (ExtraTreesRegressor,
                              HistGradientBoostingRegressor,
                              RandomForestRegressor)
from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error, root_mean_squared_error
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from smog.config import CITIES, HORIZON, TARGET
from smog.data import download, fake_data, make_dataset


def candidates():
    """Every model setting we want to try. Each one is a separate task."""
    models = {}
    for alpha in (1.0, 100.0):
        models[f"ridge_a{alpha:g}"] = make_pipeline(StandardScaler(), Ridge(alpha=alpha))
    for leaf in (5, 20):
        models[f"forest_leaf{leaf}"] = RandomForestRegressor(
            n_estimators=80, min_samples_leaf=leaf, max_features=0.5,
            n_jobs=1, random_state=0)
        models[f"extratrees_leaf{leaf}"] = ExtraTreesRegressor(
            n_estimators=80, min_samples_leaf=leaf, max_features=0.5,
            n_jobs=1, random_state=0)
    for rate in (0.03, 0.1):
        for leaves in (15, 31):
            models[f"boosting_lr{rate}_leaves{leaves}"] = HistGradientBoostingRegressor(
                learning_rate=rate, max_leaf_nodes=leaves, max_iter=250,
                early_stopping=False, random_state=0)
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


def _fit_one(name, model, X, y, X_val, y_val):
    start = time.perf_counter()
    model.fit(X, y)
    return {"model": name, "seconds": round(time.perf_counter() - start, 2),
            **scores(y_val, model.predict(X_val))}


def search(X, y, X_val, y_val, workers):
    """THE PARALLEL PART: `workers` processes share the list of models."""
    start = time.perf_counter()
    results = Parallel(n_jobs=workers, backend="loky")(
        delayed(_fit_one)(name, m, X, y, X_val, y_val)
        for name, m in candidates().items())
    return sorted(results, key=lambda r: r["rmse"]), time.perf_counter() - start


def train_city(city, df, workers, out="artifacts"):
    X, y = make_dataset(df)
    (Xtr, ytr), (Xva, yva), (Xte, yte) = split_by_time(X, y)
    results, seconds = search(Xtr, ytr, Xva, yva, workers)

    # Refit the winner on train + validation, then test ONCE on unseen data.
    best = candidates()[results[0]["model"]]
    cut = int(len(X) * 0.85) - HORIZON
    best.fit(X.iloc[:cut], y.iloc[:cut])
    model_scores = scores(yte, best.predict(Xte))
    baseline = scores(yte, Xte[TARGET])  # "tomorrow will be the same as now"

    report = {
        "city": city, "best_model": results[0]["model"],
        "test": model_scores, "baseline_test": baseline,
        "beats_baseline": model_scores["rmse"] < baseline["rmse"],
        "workers": workers, "search_seconds": round(seconds, 2),
        "rows": len(X), "data_from": str(X.index[0]), "data_to": str(X.index[-1]),
        "trained_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "all_models": results,
    }
    folder = Path(out) / city
    folder.mkdir(parents=True, exist_ok=True)
    joblib.dump({"model": best, "features": list(X.columns), "city": city},
                folder / "model.joblib", compress=3)
    (folder / "metrics.json").write_text(json.dumps(report, indent=2))
    return report


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--city", required=True, choices=sorted(CITIES))
    p.add_argument("--workers", type=int, default=os.cpu_count())
    p.add_argument("--fake", action="store_true", help="made-up data, for testing only")
    a = p.parse_args()
    data = fake_data() if a.fake else download(a.city)
    r = train_city(a.city, data, a.workers)
    print(json.dumps({k: v for k, v in r.items() if k != "all_models"}, indent=2))
