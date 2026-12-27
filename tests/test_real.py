"""Real sensors: is the city right, is nothing from the future used, does rollback work?"""
import json

import numpy as np
import pandas as pd
import pytest

from smog import realair, realserve, sensors
from smog.config import CITIES
from smog.data import fake_data

SOME = ["lahore", "gujranwala", "faisalabad", "okara", "multan", "karachi", "gwadar"]


@pytest.fixture(scope="module")
def world():
    """Made-up sensors and weather for the tests only."""
    rng = np.random.default_rng(0)
    weather = {c: fake_data(150, seed=i) for i, c in enumerate(SOME)}
    t = pd.date_range(weather["lahore"].index[0], periods=145 * 8, freq="3h", name="time")
    table = pd.DataFrame(np.nan, index=t, columns=list(CITIES))
    for c in SOME[:-1]:
        table[c] = weather[c]["pm2_5"].reindex(t) * 1.8 * np.exp(rng.normal(0, 0.1, len(t)))
    return table, weather


def test_sensors_belong_to_the_nearest_city():
    def s(lat, lon, v, age=0.0):
        return {"latitude": lat, "longitude": lon, "last_obs": v, "obs_age_h": age}
    run = {"stations": [s(31.50, 74.30, 100), s(31.52, 74.35, 200), s(31.55, 74.32, 300),
                        s(31.50, 74.30, 900, age=20.0),     # an old reading
                        s(31.50, 74.30, 985), s(31.5, 74.3, None),   # broken, empty
                        s(35.29, 75.66, 50)]}               # Skardu: far from all our cities
    assert sensors.city_values(run) == {"lahore": (200.0, 3)}


def test_features_never_use_the_future(world):
    table, weather = world
    now = table.index[-100]
    before = realair.features(table, weather)
    changed = table.copy()
    changed.loc[changed.index > now] = 9999
    later = {c: d.copy() for c, d in weather.items()}
    for d in later.values():   # future air and real weather change, the old forecasts stay
        d.loc[d.index > now, [c for c in d if not c.startswith("fc_")]] = 9999
    after = realair.features(changed, later)
    a, b = (x[x["time"] <= now].reset_index(drop=True) for x in (before, after))
    pd.testing.assert_frame_equal(a, b)


def test_hidden_city_is_really_hidden(world):
    table, weather = world
    changed = table.copy()
    changed["okara"] = 9999.0
    a, b = (realair.features(t, weather, hide=("okara",)) for t in (table, changed))
    columns = ["time", "city", *realair.HIDDEN]
    pd.testing.assert_frame_equal(a[columns], b[columns])


def test_forecast_learns_and_range_is_honest(world):
    table, weather = world
    rows = realair.dataset(table, weather)
    cut = rows["time"].quantile(0.7)
    test = rows[rows["time"] >= cut].dropna(subset=["own_24"])
    said = realair.RealAir("own").fit(rows[rows["time"] < cut]).predict(test)
    assert np.sqrt(np.mean((said - test["answer"]) ** 2)) < 40
    rng = np.random.default_rng(1)
    said = pd.Series(100 * np.exp(rng.normal(0, 0.3, 6000)))
    f = pd.DataFrame({"time": [f"2026-{m:02d}-01T00" for m in range(1, 13) for _ in range(500)],
                      "said": said, "real": said * np.exp(rng.normal(0, 0.2, 6000))})
    assert 76 <= realair.honest_range(f)["inside_percent"] <= 84


def test_official_aqi_formula():
    for pm, aqi in ((9, 50), (35.4, 100), (55.4, 150), (125.4, 200), (225.4, 300), (900, 500)):
        assert realair.to_aqi(pm) == aqi


class Fixed:
    def __init__(self, kind, times):
        self.start, self.times = realair.START[kind], times

    def predict(self, rows):
        return rows[self.start].to_numpy() * self.times


def test_live_forecast_and_automatic_rollback(world):
    table, weather = world
    store = {"models/sensors.csv.gz": None}
    base = table.iloc[:900]

    def read(key):
        if key == "models/sensors.csv.gz":
            import io
            f = io.BytesIO()
            base.to_csv(f, index_label="time", compression="gzip")
            return f.getvalue()
        return store[key]

    def write(key, value):
        store[key] = json.dumps(value).encode()

    def fetch(t):
        t = t or clock["now"].floor("3h")
        return {"init_time": f"{t.isoformat()}+00:00", "stations": [
            {"latitude": CITIES[c][0], "longitude": CITIES[c][1], "last_obs": float(table.at[t, c]), "obs_age_h": 0.0}
            for c in SOME[:-1]]}
    # Version "good" says "same as today". Version "bad" says three times too much.
    both = {"range": {k: {"low": 0.7, "high": 1.4} for k in ("own", "hidden")}}
    bundles = {v: {**both, **{k: Fixed(k, x) for k in ("own", "hidden")}} for v, x in (("good", 1), ("bad", 3))}
    store["models/real.json"] = json.dumps({"version": "bad", "previous": "good", "test": {}}).encode()
    clock, used = {}, []
    for i in range(903, 960):
        clock["now"] = table.index[i] + pd.Timedelta(minutes=40)
        r = realserve.refresh(weather, read, write, bundles.__getitem__, now=clock["now"], fetch=fetch)
        used.append(r["info"]["version"])
    assert used[0] == "bad" and used[-1] == "good" and r["info"]["rolled_back"]
    assert used == ["bad"] * used.count("bad") + ["good"] * used.count("good")
    assert "bad" in json.loads(store[realserve.BAD])
    x = r["cities"]
    assert x["lahore"]["source"] == "own" and x["lahore"]["low"] < x["lahore"]["pm"] < x["lahore"]["high"]
    assert x["gwadar"]["source"] == "none"            # no sensors within 150 km: we say so
    saved = realserve.newest_table(read, clock["now"], fetch)[0]
    assert (saved.index.to_series().diff().dropna() == sensors.STEP).all()   # no gaps


def test_a_city_works_alone_when_all_others_are_silent(world):
    table, weather = world
    t = table.copy()
    t.loc[t.index[-6:], [c for c in t if c != "lahore"]] = np.nan     # only Lahore still sends data
    bundle = {"own": Fixed("own", 1), "hidden": Fixed("hidden", 1),
              "range": {k: {"low": 0.7, "high": 1.4} for k in ("own", "hidden")}}
    bundle["own"].start = "near_24"        # this column was empty before the fix
    r = realair.live(t, weather, bundle, t.index[-1])
    assert r["lahore"]["source"] == "own" and r["lahore"]["pm"] > 0


def test_late_reports_are_asked_for_again(world):
    table, _ = world
    t = table.copy()
    late = t.index[-3]
    t.loc[late, :] = np.nan
    asked = []

    def fetch(when):
        asked.append(when)
        return {"stations": [{"latitude": CITIES[c][0], "longitude": CITIES[c][1], "last_obs": 80.0, "obs_age_h": 2.0}
                             for c in SOME]}
    out = realserve.refill(t, fetch)
    assert asked == [late] and (out.loc[late, list(SOME)] == 80).all()
    assert realserve.refill(out, fetch) is out and len(asked) == 1     # nothing is asked twice


def test_only_fresh_readings_count():
    here = {"latitude": CITIES["lahore"][0], "longitude": CITIES["lahore"][1]}
    run = {"stations": [{**here, "last_obs": 100.0, "obs_age_h": 2.0}, {**here, "last_obs": 900.0, "obs_age_h": 20.0}]}
    assert sensors.city_values(run) == {"lahore": (100.0, 1)}
