"""Measure parallel speedup:  python -m smog.benchmark --workers 1 2 4"""
from smog.train import search, split_by_time  # first: sets 1 thread per model

import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from joblib import Parallel, delayed
from joblib.externals.loky import get_reusable_executor

from smog.data import fake_data, make_dataset


def _warm(_):
    import sklearn.ensemble  # noqa: F401  load libraries before timing


def run(worker_counts, days, repeats):
    X, y = make_dataset(fake_data(days))
    (Xtr, ytr), (Xva, yva), _ = split_by_time(X, y)
    rows = []
    for w in worker_counts:
        get_reusable_executor().shutdown(wait=True)
        Parallel(n_jobs=w)(delayed(_warm)(i) for i in range(w * 2))
        best = min(search(Xtr, ytr, Xva, yva, w)[1] for _ in range(repeats))
        rows.append({"workers": w, "seconds": round(best, 2)})
    for r in rows:
        r["speedup"] = round(rows[0]["seconds"] / r["seconds"], 2)
        r["efficiency"] = round(r["speedup"] / r["workers"], 2)
        if r["workers"] > 1:  # Karp-Flatt: measured serial fraction
            p = r["workers"]
            r["serial_fraction"] = round((1 / r["speedup"] - 1 / p) / (1 - 1 / p), 3)
    return rows


def plot(rows, path):
    w = [r["workers"] for r in rows]
    fig, ax = plt.subplots(figsize=(6, 4))
    ax.plot(w, w, "--", color="grey", label="Ideal")
    ax.plot(w, [r["speedup"] for r in rows], "o-", color="#1f6feb", label="Measured")
    ax.set(xlabel="Parallel workers", ylabel="Speedup (times faster)",
           title="Speedup of parallel model training", xticks=w)
    ax.legend()
    fig.tight_layout()
    fig.savefig(path, dpi=150)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--workers", type=int, nargs="+", default=[1, 2, 4])
    p.add_argument("--days", type=int, default=1095)
    p.add_argument("--repeats", type=int, default=2)
    a = p.parse_args()
    if a.workers[0] != 1:
        p.error("the first worker count must be 1, because speedup is compared with it")
    out = Path("artifacts/benchmark")
    out.mkdir(parents=True, exist_ok=True)
    result = run(a.workers, a.days, a.repeats)
    (out / "speedup.json").write_text(json.dumps(result, indent=2))
    plot(result, out / "speedup.png")
    print(json.dumps(result, indent=2))
