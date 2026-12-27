"""The live part: newest sensor readings -> forecast -> check -> roll back if it is bad."""
import io
import json

import numpy as np
import pandas as pd

from smog import realair
from smog.config import CITIES
from smog.sensors import STEP, add_missing, city_values, get_run, read_table, run_time

TABLE = "predictions/real/sensors.json"
RECORDS = "predictions/real/records.json"
BAD = "predictions/real/bad.json"
KEEP = pd.Timedelta(days=14)
OLD = pd.Timedelta(hours=9)      # sensor readings older than this are not used
JUDGE = 100                      # finished forecasts needed before a version is judged
THIN = 0.6                       # ask again for a report with less than 60% of the usual cities
WORSE = 1.25                     # bad: 25% worse than simply saying "same as today"


def _load(read, key, default):
    try:
        return json.loads(read(key))
    except Exception:
        return default


def newest_table(read, now, fetch=get_run):
    """The last days of sensor readings, plus how many sensors every city has now."""
    saved = _load(read, TABLE, None)
    table = None
    if saved:
        table = pd.DataFrame.from_dict(saved, orient="index").reindex(columns=list(CITIES)).astype(float)
        table.index = pd.to_datetime(table.index)
    if table is None or now - table.index[-1] > pd.Timedelta(days=2):
        table = read_table(io.BytesIO(read("models/sensors.csv.gz")))
    table = table.sort_index()
    table = table[table.index > now - KEEP] if (table.index > now - KEEP).any() else table.tail(1)
    run = fetch(None)
    t = run_time(run)
    values = city_values(run)
    if t - STEP > table.index[-1]:
        table = add_missing(table, until=t - STEP, most=40, pause=0.2, fetch=fetch)
    table.loc[t, list(CITIES)] = [values.get(c, (np.nan,))[0] for c in CITIES]
    return table.sort_index(), {c: n for c, (_, n) in values.items()}


def refill(table, fetch=get_run, most=3):
    """Sometimes a report comes before the sensors have sent their data. Ask for the emptiest ones again."""
    day = table.tail(realair.DAY + 1).iloc[:-1]
    found = day.notna().sum(axis=1)
    usual = table.notna().sum(axis=1).median()
    for t in found[found < THIN * usual].sort_values().index[:most]:
        try:
            run = fetch(t)
        except Exception as e:      # the old values stay
            print("no second try for", t, type(e).__name__)
            break
        for c, (v, _) in (city_values(run) if run else {}).items():
            if pd.isna(table.at[t, c]):
                table.loc[t, c] = v
    return table


def to_json(table):
    return {t.isoformat(): {c: v for c, v in row.items() if pd.notna(v)} for t, row in table.iterrows()}


def pick_version(pointer, bad):
    """Normally the newest version. If it failed in real life, the one before it."""
    if pointer["version"] in bad and pointer.get("previous") and pointer["previous"] not in bad:
        return pointer["previous"]
    return pointer["version"]


def judge(records, table):
    """Compare every finished forecast with what the sensors showed afterwards."""
    after = table.asfreq("3h").rolling(realair.DAY, min_periods=realair.ENOUGH).mean().shift(-realair.DAY)
    for t, r in records.items():
        for c, x in r["cities"].items():
            when = pd.Timestamp(t)
            if x[3] is None and when in after.index and pd.notna(after.at[when, c]):
                x[3] = round(float(after.at[when, c]), 1)
    rows = [(r["version"], *x[:4]) for r in records.values() for x in r["cities"].values() if x[3] is not None]
    f = pd.DataFrame(rows, columns=["version", "said", "low_high", "today", "real"])
    out = {"checked": len(f), "versions": {}}
    if len(f):
        inside = [lo <= v <= hi for (lo, hi), v in zip(f["low_high"], f["real"])]
        out.update(error=_rmse(f["said"], f["real"]), same=_rmse(f["today"], f["real"]),
                   inside_percent=round(100 * float(np.mean(inside))))
    for v, g in f.groupby("version"):
        out["versions"][v] = {"checked": len(g), "error": _rmse(g["said"], g["real"]),
                              "same": _rmse(g["today"], g["real"])}
    return out


def _rmse(a, b):
    return round(float(np.sqrt(((a - b) ** 2).mean())), 1)


def refresh(weather, read, write, load_bundle, now=None, fetch=get_run):
    """Returns {"cities": {...}, "info": {...}}. Called once an hour."""
    now = pd.Timestamp(now or pd.Timestamp.now("UTC").tz_localize(None))
    table, counts = newest_table(read, now, fetch)
    table = refill(table, fetch)
    write(TABLE, to_json(table))
    if now - table.index[-1] > OLD:
        raise ValueError(f"the newest sensor reading is from {table.index[-1]}")
    records, bad = _load(read, RECORDS, {}), _load(read, BAD, {})
    score = judge(records, table)
    pointer = json.loads(read("models/real.json"))
    mine = score["versions"].get(pointer["version"])
    # AUTOMATIC ROLLBACK: nobody has to notice the problem or press a button.
    if (mine and pointer["version"] not in bad and pointer.get("previous")
            and mine["checked"] >= JUDGE and mine["error"] > WORSE * mine["same"]):
        bad[pointer["version"]] = {"at": now.isoformat(), **mine}
        write(BAD, bad)
        print("ROLLBACK: version", pointer["version"], "failed", mine)
    version = pick_version(pointer, bad)
    cities = realair.live(table, weather, load_bundle(version), now, counts)
    key = table.index[-1].isoformat()
    if key not in records:
        records[key] = {"version": version, "cities": {
            c: [x["pm"], [x["low"], x["high"]], x["today"], None]
            for c, x in cities.items() if x["source"] == "own"}}
    limit = (now - KEEP).isoformat()
    write(RECORDS, {t: r for t, r in sorted(records.items()) if t > limit})
    return {"cities": cities, "info": {
        "time": key + "Z", "sensors": sum(counts.values()), "version": version,
        "rolled_back": version != pointer["version"], "test": pointer["test"],
        "score": {k: v for k, v in score.items() if k != "versions"}}}
