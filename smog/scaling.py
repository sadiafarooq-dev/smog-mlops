"""Measure DISTRIBUTED speedup: the same 30 cities on 1, 2, 5 and 10 machines.

    python -m smog.scaling run --machines 5 --index 0 --trial 1
    python -m smog.scaling report
"""
from smog.train import search, split_by_time  # first: sets 1 thread per model

import argparse
import json
import os
import sys
import time
from statistics import median
from pathlib import Path

from smog.config import CITIES
from smog.data import fake_data, make_dataset

OUT = Path("artifacts/scaling")


def run(machines, index, days, trial=1):
    started = float(os.environ.get("JOB_START") or time.time())
    setup = time.time() - started  # installing Python and libraries
    mine = [i for i in range(len(CITIES)) if i % machines == index]
    begin = time.perf_counter()
    for i in mine:
        X, y = make_dataset(fake_data(days, seed=i))
        (Xtr, ytr), (Xva, yva), _ = split_by_time(X, y)
        search(Xtr, ytr, Xva, yva, os.cpu_count())
    row = {"trial": trial, "machines": machines, "index": index, "cities": len(mine),
           "setup_seconds": round(setup, 2),
           "work_seconds": round(time.perf_counter() - begin, 2)}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"part-{trial}-{machines}-{index}.json").write_text(json.dumps(row))
    return row


def combine(parts):
    """A group is finished only when its SLOWEST machine is finished.

    GitHub's machines are not equally fast, so the test is repeated on new
    machines and we use the middle result (median).
    """
    rows = []
    for n in sorted({p["machines"] for p in parts}):
        work, total = [], []
        for trial in sorted({p["trial"] for p in parts}):
            group = [p for p in parts if p["machines"] == n and p["trial"] == trial]
            if len(group) != n:
                print(f"::warning::trial {trial} with {n} machines is not complete", file=sys.stderr)
                continue
            work.append(max(p["work_seconds"] for p in group))
            total.append(max(p["work_seconds"] + p["setup_seconds"] for p in group))
        if not work:
            raise SystemExit(f"no complete trial with {n} machines")
        rows.append({"machines": n, "trials": len(work), "all_trials": work,
                     "work_seconds": round(median(work), 2),
                     "total_seconds": round(median(total), 2)})
    for r in rows:
        r["speedup"] = round(rows[0]["work_seconds"] / r["work_seconds"], 2)
        r["efficiency"] = round(r["speedup"] / r["machines"], 2)
        r["speedup_with_setup"] = round(rows[0]["total_seconds"] / r["total_seconds"], 2)
    return rows


def report():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    rows = combine([json.loads(f.read_text())
                    for f in Path("artifacts").rglob("part-*.json")])
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "machines.json").write_text(json.dumps(rows, indent=2))
    # The website reads this file.
    workers = [json.loads(f.read_text()) for f in Path("artifacts").rglob("speedup.json")]
    (OUT / "speedtests.json").write_text(json.dumps(
        {"measured": time.strftime("%Y-%m-%d"), "cities": len(CITIES),
         "machines": rows, "workers": workers[0] if workers else []}))
    n = [r["machines"] for r in rows]
    fig, ax = plt.subplots(figsize=(6.4, 4.2))
    ax.plot(n, n, "--", color="grey", label="Ideal")
    ax.plot(n, [r["speedup"] for r in rows], "o-", color="#1f6feb", label="Training only")
    ax.plot(n, [r["speedup_with_setup"] for r in rows], "s-", color="#d1602b",
            label="Including machine setup")
    ax.set(xlabel="Cloud machines", ylabel="Speedup (times faster)",
           title="Distributed training of 30 cities", xticks=n)
    ax.legend()
    fig.tight_layout()
    fig.savefig(OUT / "machines.png", dpi=150)
    print("## Distributed speedup\n")
    print("| Machines | Training time (s), middle of all trials | Speedup | Efficiency | Speedup with setup |")
    print("|---|---|---|---|---|")
    for r in rows:
        print(f"| {r['machines']} | {r['work_seconds']} | {r['speedup']} | "
              f"{r['efficiency']:.0%} | {r['speedup_with_setup']} |")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=["run", "report"])
    p.add_argument("--machines", type=int, default=1)
    p.add_argument("--index", type=int, default=0)
    p.add_argument("--trial", type=int, default=1)
    p.add_argument("--days", type=int, default=1095)
    a = p.parse_args()
    if a.action == "run":
        print(run(a.machines, a.index, a.days, a.trial))
    else:
        report()
