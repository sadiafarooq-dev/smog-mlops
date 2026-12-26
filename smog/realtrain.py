"""Every day: get new sensor readings, retrain the real-air models, and check them.

    python -m smog.realtrain

A new version goes live only if it beats "tomorrow will be the same as today" on the
newest 30 days, which it did not see. Old versions stay in storage for a rollback.
"""
import io
import json
import os
import time
from datetime import datetime, timezone

import joblib
import pandas as pd

from smog import realair, wind
from smog.cluster import bucket, client, load_data
from smog.sensors import add_missing

TEST_DAYS = 30


def check(rows, extra=()):
    """Train without the newest 30 days, then forecast them."""
    first = rows["time"].max() - pd.Timedelta(days=TEST_DAYS)
    test = rows[(rows["time"] >= first)].dropna(subset=["own_24"])
    train = rows[rows["time"] < first - pd.Timedelta(hours=48)]
    said = pd.Series(realair.RealAir("own", extra).fit(train).predict(test), index=test.index)
    return {"error": realair._error(test["answer"], said), "same": realair._error(test["answer"], test["own_24"]),
            "forecasts": len(test), "from": f"{first:%Y-%m-%d}", "to": f"{rows['time'].max():%Y-%m-%d}"}


def train(table, weather, evidence, wind_result=None):
    rows = realair.dataset(table, weather)   # the 'hidden' model never sees the own_ columns
    # The wind goes into the live model only if it passed the test.
    use = bool(wind_result and wind_result["forecast"]["helps"] and set(wind.COLUMNS) <= set(rows))
    extra = wind.COLUMNS if use else ()
    result = {**check(rows, extra), "wind": use}
    bundle = {"own": realair.RealAir("own", extra).fit(rows), "hidden": realair.RealAir("hidden").fit(rows)}
    bundle["range"] = {k: evidence[k]["range"] for k in ("own", "hidden")}
    if use:
        bundle["range"]["own"] = wind_result["forecast"]["range"]
    return bundle, result


def wind_step(table, weather, get, put):
    """New wind data every day. The big test runs every week, and when you press the button."""
    result = json.loads(get("wind.json") or "null")
    try:
        weather = wind.join(weather, wind.update(get, put))
        missing = [c for c, d in weather.items() if wind.NOW not in d]
        if missing:
            raise ValueError(f"no wind yet for {missing}")
        old = not result or time.time() - pd.Timestamp(result["measured"]).timestamp() > 7 * 86400
        if old or os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch":
            result = wind.run(table, weather)
            put("wind.json", json.dumps(result).encode())
    except Exception as e:       # the forecasts go on without the wind
        print(f"::warning::wind step: {type(e).__name__}: {e}")
        return weather, None
    return weather, result


def main():
    s3, b = client(), bucket()

    def put(name, body):
        s3.put_object(Bucket=b, Key=f"models/{name}", Body=body)

    def get(name):
        try:
            return s3.get_object(Bucket=b, Key=f"models/{name}")["Body"].read()
        except s3.exceptions.NoSuchKey:
            return None

    table, weather = load_data()
    table = add_missing(table)
    text = io.BytesIO()
    table.round(1).to_csv(text, index_label="time", compression="gzip")
    put("sensors.csv.gz", text.getvalue())

    saved = get("evidence.json")
    evidence = json.loads(saved) if saved else json.load(open("app/evidence.json"))
    start = time.time()
    weather, wind_result = wind_step(table, weather, get, put)
    bundle, result = train(table, weather, evidence, wind_result)
    print(f"trained in {time.time() - start:.0f} s:", result)
    old = json.loads(get("real.json") or "{}")
    if result["error"] >= result["same"]:
        print("::warning::The new real-air model does not beat 'same as today'. The old one stays live.")
        return
    version = f"{datetime.now(timezone.utc):%Y%m%d-%H%M}"
    out = io.BytesIO()
    joblib.dump(bundle, out, compress=3)
    put(f"real/{version}.joblib", out.getvalue())           # first the model...
    put("real.json", json.dumps({                           # ...then the pointer to it
        "version": version, "previous": old.get("version"), "test": result,
        "trained_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}).encode())
    print(f"version {version} is live, {len(out.getvalue()) / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
