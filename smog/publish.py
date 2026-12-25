"""Collect what goes live: promoted models, calibration, and the parallel timeline."""
import json
import shutil
from collections import defaultdict
from pathlib import Path


def lab(reports, machines):
    """When did every worker on every machine train which model?"""
    out = []
    for m in sorted(machines, key=lambda m: m["machine"]):
        mine = [reports[c] for c in m["cities"] if c in reports]
        workers, tasks = {}, []
        for r in mine:
            for t in sorted(r["all_models"], key=lambda t: t["started"]):
                w = workers.setdefault((r["city"], t["worker"]), None)
                if w is None:  # number the workers 0, 1, 2... again for every city
                    w = sum(1 for k, v in workers.items() if k[0] == r["city"] and v is not None)
                    workers[(r["city"], t["worker"])] = w
                tasks.append([r["city"], w, t["model"], t["started"], t["ended"]])
        out.append({"machine": m["machine"], "workers": m["workers"], "cities": m["cities"],
                    "downloads": m["downloads"],
                    "phases": {r["city"]: r["phase"] for r in mine}, "tasks": tasks})
    if not out:
        return None
    zero = min(d["started"] for m in out for d in m["downloads"].values())
    for m in out:
        for group in (m["downloads"], m["phases"]):
            for d in group.values():
                d["started"], d["ended"] = round(d["started"] - zero, 2), round(d["ended"] - zero, 2)
        for t in m["tasks"]:
            t[3], t[4] = round(t[3] - zero, 2), round(t[4] - zero, 2)
    return {"started_at": zero, "machines": out}


def main():
    out = Path("release")
    out.mkdir(exist_ok=True)
    reports, promoted = {}, defaultdict(int)
    for f in sorted(Path("artifacts").rglob("metrics.json")):
        r = json.loads(f.read_text())
        reports[r["city"]] = r
        # Sent every day, also when the old model stays live.
        (out / f"{r['city']}.calibration.json").write_text(json.dumps(r["calibration"]))
        promoted[r["promoted"]] += 1
        if r["promoted"]:
            shutil.copy(f.parent / "model.joblib", out / f"{r['city']}.joblib")
            shutil.copy(f, out / f"{r['city']}.json")
    for f in Path("artifacts").rglob("*.data.csv.gz"):  # tomorrow only new days are needed
        shutil.copy(f, out / f.name)
    machines = [json.loads(f.read_text()) for f in Path("artifacts").rglob("machine-*.json")]
    timeline = lab(reports, machines)
    if timeline:
        (out / "lab.json").write_text(json.dumps(timeline))
    print("going live:", promoted[True], "| kept old:", promoted[False])


if __name__ == "__main__":
    main()
