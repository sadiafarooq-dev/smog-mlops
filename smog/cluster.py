"""THE CRASH TEST: the same real work on 5 cloud machines, shared in different ways.

    python -m smog.cluster run --machine 0 --machines 5 --trial 1
    python -m smog.cluster report

The work is not made up. It is the honest test of the real-air forecast (smog/realair.py):
more than 100 tasks, and each one trains models on real sensor data.

  fixed        every machine gets its list at the start
  queue        a free worker takes the next task from the shared queue
  fixed_crash  a fixed list, and the last machine is killed in the middle of its work
  queue_crash  the queue, and the last machine is killed in the middle of its work
"""
import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[_v] = "1"

import argparse
import json
import multiprocessing as mp
import platform
import signal
import time
import traceback
from pathlib import Path

from smog import realair
from smog.queue import Queue

MODES = ["fixed", "queue", "fixed_crash", "queue_crash"]
LIMIT = 15 * 60          # a phase may never run longer than this
OUT = Path("artifacts/cluster")


def client():
    import boto3
    from botocore.config import Config
    return boto3.client("s3", config=Config(retries={"max_attempts": 8, "mode": "standard"},
                                            connect_timeout=10, read_timeout=20))


def bucket():
    if os.environ.get("BUCKET"):
        return os.environ["BUCKET"]
    import boto3
    return f"smog-mlops-{boto3.client('sts').get_caller_identity()['Account']}"


def cpu():
    """The exact type of processor. GitHub does not give every job the same one."""
    try:
        text = Path("/proc/cpuinfo").read_text()
        return next(x.split(":")[1].strip() for x in text.splitlines() if x.startswith("model name"))
    except (OSError, StopIteration):
        return platform.machine()


def key(task):
    return task.replace("|", "~")


def worker(prefix, machine, number, machines, workers, tasks, mode, data, do):
    """One CPU. It repeats: get a task, do it, save the result."""
    me = f"{machine}-{number}"
    q = Queue(client(), bucket(), prefix, me)
    clean = {key(t): t for t in tasks}
    table, weather = data
    mine = list(clean)[machine * workers + number::machines * workers]
    while True:
        if mode.startswith("fixed"):
            if not mine:
                return
            name, version, taken_from = mine.pop(0), None, None
        else:
            got = q.take(list(clean))
            if got[0] == "done":
                return
            if got[0] == "wait":
                time.sleep(0.5)
                continue
            name, version, taken_from = got
        started = time.time()
        q.put(f"log/{name}~{me}.json", {"started": started})   # so lost work can be seen
        if version:
            rows = q.work(name, version, lambda t: do(clean[t], table, weather))
        else:
            rows = do(clean[name], table, weather)
        q.finish(name, {"worker": me, "machine": machine, "cpu": cpu(), "started": started, "ended": time.time(),
                        "taken_from": taken_from, "rows": rows})


def wait_for_everyone(q, name, machine, machines, limit=600):
    """A barrier: nobody starts before all machines are ready."""
    q.put(f"ready/{name}-{machine}.json", {"cpu": cpu()})
    end = time.time() + limit
    while time.time() < end:
        here = [n for n in q.names("ready") if n.startswith(name + "-")]
        if len(here) >= machines:
            return
        time.sleep(1)
    raise SystemExit(f"only {len(here)} of {machines} machines arrived for {name}")


def phase(mode, base, machine, machines, workers, tasks, data, do=realair.run_task, ctx="fork"):
    prefix = f"{base}/{mode}"
    q = Queue(client(), bucket(), prefix, f"boss-{machine}")
    wait_for_everyone(q, "start", machine, machines)
    begin = time.time()
    ctx = mp.get_context(ctx)
    team = [ctx.Process(target=worker, args=(prefix, machine, i, machines, workers, tasks, mode, data, do))
            for i in range(workers)]
    for p in team:
        p.start()
    crash = mode.endswith("crash") and machine == machines - 1
    killed = None
    while any(p.is_alive() for p in team):
        if time.time() - begin > LIMIT:
            break
        if crash and killed is None:
            saved = [n for n in q.names("done")]
            started = [n for n in q.names("log") if n.split("~")[-1].startswith(f"{machine}-")]
            # Kill it after a third of all work, while every CPU of this machine is busy.
            if len(saved) >= len(tasks) / 3 and len(started) >= workers:
                for p in team:
                    os.kill(p.pid, signal.SIGKILL)   # no goodbye, like a power cut
                # This small program stays alive only to write down the time.
                killed = time.time()
                print("machine", machine, "was killed", flush=True)
        time.sleep(0.5)
    for p in team:
        if p.is_alive():
            p.kill()
        p.join()
    q.put(f"machine/{machine}.json", {"begin": begin, "end": time.time(), "killed": killed})
    wait_for_everyone(q, "end", machine, machines, LIMIT)
    print(mode, f"{time.time() - begin:.1f} s", flush=True)


def load_data():
    from smog.config import CITIES
    from smog.data import download, saved_data
    table = read_sensors()
    weather = {}
    for c in CITIES:  # the file saved by the daily training is enough
        old = saved_data(c)
        weather[c] = download(c) if old is None else old
    return table, weather


def read_sensors():
    """The newest saved sensor table, or the one inside this repository."""
    import io
    from smog.sensors import read_table
    try:
        return read_table(io.BytesIO(client().get_object(
            Bucket=bucket(), Key="models/sensors.csv.gz")["Body"].read()))
    except Exception as e:
        print("using the sensor history of the repository:", type(e).__name__)
        return read_table()


def compare(one, two):
    """Are the answers of two rounds the same? {task: (cpu, rows)} for each round.

    Different types of CPU round the last digit differently, which can change a forecast
    a little. So tasks that ran on the same type of CPU both times are counted separately.
    """
    out = {"same_cpu": 0, "same_cpu_equal": 0, "forecasts": 0, "changed": 0, "sum": 0.0, "largest": 0.0}
    for t in one.keys() & two.keys():
        (cpu1, a), (cpu2, b) = one[t], two[t]
        if cpu1 == cpu2:
            out["same_cpu"] += 1
            out["same_cpu_equal"] += a == b
        if [r[:3] for r in a] != [r[:3] for r in b]:
            raise ValueError(f"{t}: the two rounds did not test the same days")
        moved = [abs(x[3] - y[3]) for x, y in zip(a, b)]
        out["forecasts"] += len(moved)
        out["changed"] += sum(m > 0 for m in moved)
        out["sum"] += sum(moved)
        out["largest"] = round(max([out["largest"], *moved]), 1)
    out["sum"] = round(out["sum"], 1)
    return out


def collect(q, mode, tasks):
    """Read everything one phase left behind in S3."""
    from concurrent.futures import ThreadPoolExecutor
    names = q.names("done")
    with ThreadPoolExecutor(16) as pool:
        done = dict(zip(names, pool.map(lambda n: q.get(f"done/{n}.json"), names)))
        machines = {int(n): q.get(f"machine/{n}.json") for n in q.names("machine")}
        logs = list(q.names("log"))
        begun = dict(zip(logs, pool.map(lambda n: q.get(f"log/{n}.json")["started"], logs)))
    zero = min(m["begin"] for m in machines.values())
    end = max(d["ended"] for d in done.values())
    killed = next(((k, m["killed"]) for k, m in machines.items() if m["killed"]), None)
    out = {"mode": mode, "tasks": len(tasks), "finished": len(done), "seconds": round(end - zero, 1),
           "timeline": [[d["machine"], int(d["worker"].split("-")[1]), n.replace("~", "|"),
                         round(d["started"] - zero, 1), round(d["ended"] - zero, 1),
                         d["taken_from"]] for n, d in done.items()]}
    last = {}
    for d in done.values():
        last[d["machine"]] = max(last.get(d["machine"], 0), round(d["ended"] - zero, 1))
    out["machine_finished"] = {str(k): v for k, v in sorted(last.items())}
    if killed:
        machine, at = killed
        lost = []
        for n, started in begun.items():
            task, w = n.rsplit("~", 1)
            if w.startswith(f"{machine}-") and (task not in done or done[task]["worker"] != w):
                lost.append((task, int(w.split("-")[1]), round(started - zero, 1)))
        saved = [done[t] for t, _, _ in lost if t in done]
        out["crash"] = {
            "machine": machine, "at": round(at - zero, 1), "interrupted": len(lost),
            "blocks": [[machine, w, t.replace("~", "|"), s] for t, w, s in lost],
            "never_done": len(tasks) - len(done),
            "noticed_after": round(min(d["started"] for d in saved) - at, 1) if saved else None,
            "recovered_after": round(max(d["ended"] for d in saved) - at, 1) if saved else None}
    return out, {n.replace("~", "|"): (d["cpu"], d["rows"]) for n, d in done.items()}


def run(machine, machines, trial, workers):
    base = f"models/queue/{os.environ.get('GITHUB_RUN_ID', 'local')}-{os.environ.get('GITHUB_RUN_ATTEMPT', '1')}/{trial}"
    data = load_data()
    # Every machine must have exactly the same list of tasks.
    q = Queue(client(), bucket(), base, f"boss-{machine}")
    if machine == 0:
        q.put("tasks.json", realair.tasks(data[0], min(w.index[-1] for w in data[1].values())))
        q.put("ready/tasks-x.json", 1)
    end = time.time() + 600
    while "tasks-x" not in q.names("ready"):
        if time.time() > end:
            raise SystemExit("machine 1 never arrived")
        time.sleep(1)
    tasks = q.get("tasks.json")
    for mode in MODES:
        phase(mode, base, machine, machines, workers, tasks, data)
    if machine == 0:
        OUT.mkdir(parents=True, exist_ok=True)
        phases, answers = [], {}
        for mode in MODES:
            p, rows = collect(Queue(client(), bucket(), f"{base}/{mode}", "boss"), mode, tasks)
            phases.append(p)
            answers[mode] = rows
        (OUT / f"trial-{trial}.json").write_text(json.dumps(
            {"trial": trial, "machines": machines, "workers": workers, "phases": phases,
             "cpus": sorted({c for c, _ in answers["fixed"].values()}),
             "answers": compare(answers["fixed"], answers["queue_crash"])}))
        if trial == 1:
            (OUT / "answers.json").write_text(json.dumps(
                {t: rows for t, (_, rows) in answers["queue_crash"].items()}))


def _waiting(p):
    """How long the first machine to finish had nothing to do (a killed machine does not count)."""
    dead = str(p.get("crash", {}).get("machine"))
    ends = [v for k, v in p["machine_finished"].items() if k != dead]
    return max(ends) - min(ends)


def combine(trials):
    """The middle result of all trials, and the full timeline of the first one."""
    from statistics import median
    out = {"machines": trials[0]["machines"], "workers": trials[0]["workers"], "trials": len(trials),
           "tasks": trials[0]["phases"][0]["tasks"], "measured": time.strftime("%Y-%m-%d"), "modes": {}}
    for i, mode in enumerate(MODES):
        ps = [t["phases"][i] for t in trials]
        row = {"seconds": median(p["seconds"] for p in ps), "all_seconds": [p["seconds"] for p in ps],
               "finished": min(p["finished"] for p in ps),
               "waiting": round(median(_waiting(p) for p in ps), 1)}
        if "crash" in ps[0]:
            for k in ("interrupted", "never_done", "noticed_after", "recovered_after"):
                v = [p["crash"][k] for p in ps if p["crash"][k] is not None]
                row[k] = round(median(v), 1) if v else None
        row["timeline"], row["crash"] = ps[0]["timeline"], ps[0].get("crash")
        out["modes"][mode] = row
    # Answers without a crash compared with answers after a crash, all trials together.
    a = [t["answers"] for t in trials]
    out["answers"] = {k: sum(x[k] for x in a) for k in ("same_cpu", "same_cpu_equal", "forecasts", "changed")}
    out["answers"]["largest"] = max(x["largest"] for x in a)
    out["answers"]["average"] = round(sum(x["sum"] for x in a) / max(1, out["answers"]["forecasts"]), 3)
    out["cpus"] = sorted({c for t in trials for c in t["cpus"]})
    return out


def report():
    trials = [json.loads(f.read_text()) for f in sorted(Path("artifacts").rglob("trial-*.json"))]
    if not trials:
        raise SystemExit("no complete trial")
    result = combine(trials)
    answers = json.loads(next(Path("artifacts").rglob("answers.json")).read_text())
    evidence = realair.score(answers)
    s3, b = client(), bucket()
    for name, value in (("cluster.json", result), ("evidence.json", evidence)):
        s3.put_object(Bucket=b, Key=f"models/{name}", Body=json.dumps(value).encode(),
                      ContentType="application/json")
    print("## Crash test\n\n| Way to share the work | Time (s) | Tasks finished | Fastest machine waited (s) |")
    print("|---|---|---|---|")
    for mode, m in result["modes"].items():
        print(f"| {mode} | {m['seconds']} | {m['finished']} of {result['tasks']} | {m['waiting']} |")
    c = result["modes"]["queue_crash"]
    print(f"\nThe crash stopped {c['interrupted']} tasks. They were noticed after {c['noticed_after']} s "
          f"and finished after {c['recovered_after']} s.")
    x = result["answers"]
    print(f"\nAnswers without and with a crash: on the same type of CPU **{x['same_cpu_equal']} of {x['same_cpu']}** "
          f"tasks gave exactly the same answers. Over all {x['forecasts']} forecasts the average change was "
          f"{x['average']} and the largest {x['largest']} (PM2.5). Machines: {', '.join(result['cpus'])}.")
    print("\n## Real sensors: average error (PM2.5)\n\n| Test | Forecasts | Ours | Same as today | Nearby cities | Satellite-based |")
    print("|---|---|---|---|---|---|")
    for k, e in evidence.items():
        x = e["error"]
        print(f"| {k} | {e['forecasts']} | **{x['said']}** | {x.get('today', '-')} | {x['nearby']} | {x['satellite']} |")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=["run", "report"])
    p.add_argument("--machine", type=int, default=0)
    p.add_argument("--machines", type=int, default=5)
    p.add_argument("--trial", type=int, default=1)
    p.add_argument("--workers", type=int, default=os.cpu_count())
    a = p.parse_args()
    if a.action == "run":
        try:
            run(a.machine, a.machines, a.trial, a.workers)
        except Exception:
            traceback.print_exc()
            raise SystemExit(1)
    else:
        report()
