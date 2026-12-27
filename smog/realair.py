"""Forecast what the REAL SENSORS will show over the next 24 hours (average PM2.5).

Two models:
  own     the city has working sensors. It starts from the city's last 24 hours.
  hidden  the city has none. It starts from nearby cities that do have sensors.
Both learn how much HIGHER or LOWER tomorrow will be, using satellite-based data,
the weather, the weather forecast and the nearby cities.
"""
import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import numpy as np
import pandas as pd
from sklearn.ensemble import ExtraTreesRegressor, HistGradientBoostingRegressor

from smog import wind
from smog.config import CITIES, WEATHER_VARS
from smog.sensors import km

DAY = 8                # 8 readings, one every 3 hours, make one day
ENOUGH = 6             # at least 6 of the 8 are needed for a daily average
FAR_KM = 150           # further than this, nearby sensors say too little
SMOG = 75              # a "smog day": the daily limit in Pakistan's clean air policy
FIRST_TEST = "2025-07-01"
DIST = {a: {b: km(CITIES[a], CITIES[b]) for b in CITIES} for a in CITIES}


def nearby(values, city, hide=()):
    """Average of the other cities. Closer cities count more (1 / distance squared)."""
    others = [c for c in values if c != city and c not in hide]
    w = np.array([1 / DIST[city][c] ** 2 for c in others])
    v = np.log(values[others])
    ok = v.notna()
    return np.exp((v.fillna(0) * w).sum(axis=1) / (ok * w).sum(axis=1).replace(0, np.nan))


def features(table, weather, hide=(), sign=1):
    """One row per city and time. `table` has the sensors, `weather` the hourly data.

    Every value was already known at that time. The weather forecast for the next
    24 hours is the one that people really had, not what happened later.
    """
    s = table.asfreq("3h")
    day = s.rolling(DAY, min_periods=ENOUGH).mean()
    half = s.rolling(2, min_periods=1).mean()
    out = []
    for city, d in weather.items():
        d = d.asfreq("h").ffill(limit=3)
        x = pd.DataFrame(index=s.index)
        x["own_24"] = day[city]
        x["own_6"] = half[city] / day[city]
        x["own_before"] = day[city] / day[city].shift(DAY)
        x["own_72"] = s[city].rolling(3 * DAY, min_periods=2 * DAY).mean() / day[city]
        x["near_24"] = nearby(day, city, hide)
        x["near_6"] = nearby(half, city, hide) / x["near_24"]
        x["near_before"] = x["near_24"] / x["near_24"].shift(DAY)
        for v in ("pm2_5", "pm10", "nitrogen_dioxide"):
            x[f"sat_{v}"] = d[v].rolling(24).mean()
        x["sat_6"] = d["pm2_5"].rolling(6).mean()
        for v in WEATHER_VARS:
            x[f"now_{v}"] = d[v].rolling(24).mean()
            x[f"next_{v}"] = d[f"fc_{v}"].rolling(24, min_periods=20).mean().shift(-24)
        x["year_sin"] = np.sin(2 * np.pi * x.index.dayofyear / 365.25)
        x["year_cos"] = np.cos(2 * np.pi * x.index.dayofyear / 365.25)
        x["hour"] = x.index.hour
        if wind.NOW in d and wind.NEXT in d:      # which cities does the wind come from?
            wind.add_columns(x, day, city, d, [c for c in day if c != city and c not in hide], DIST, sign)
        x["city"] = city
        out.append(x)
    return pd.concat(out).rename_axis("time").reset_index()


OWN = ["own_24", "own_6", "own_before", "own_72", "near_24", "near_6", "near_before",
       "sat_pm2_5", "sat_pm10", "sat_nitrogen_dioxide", "sat_6",
       *[f"now_{v}" for v in WEATHER_VARS], *[f"next_{v}" for v in WEATHER_VARS],
       "year_sin", "year_cos", "hour"]
HIDDEN = [c for c in OWN if not c.startswith("own_")]
COLUMNS = {"own": OWN, "hidden": HIDDEN}
START = {"own": "own_24", "hidden": "near_24"}


def dataset(table, weather, hide=(), sign=1):
    """Features plus the answer: the real average of the NEXT 24 hours."""
    rows = features(table, weather, hide, sign)
    after = table.asfreq("3h").rolling(DAY, min_periods=ENOUGH).mean().shift(-DAY)
    answer = after.rename_axis("time").reset_index().melt("time", var_name="city", value_name="answer")
    rows = rows.merge(answer, on=["time", "city"]).dropna(subset=["answer", "sat_pm2_5", "near_24"])
    return rows[rows["time"].dt.hour % 6 == 0].reset_index(drop=True)


class RealAir:
    """Two different learners. Their average is steadier than either one."""

    def __init__(self, kind, extra=()):
        self.kind, self.columns, self.start = kind, [*COLUMNS[kind], *extra], START[kind]

    def fit(self, rows):
        rows = rows.dropna(subset=[self.start])
        self.middle = rows[self.columns].median()
        X = rows[self.columns].fillna(self.middle)
        y = np.log(rows["answer"] / rows[self.start])
        # Lahore has far more history than Okara. This keeps it from taking over.
        w = 1 / np.sqrt(rows.groupby("city")["answer"].transform("size"))
        self.models = [
            HistGradientBoostingRegressor(max_iter=250, learning_rate=0.04, max_leaf_nodes=12,
                                          min_samples_leaf=60, l2_regularization=5,
                                          early_stopping=False, random_state=0),
            ExtraTreesRegressor(100, min_samples_leaf=10, max_features=0.4, random_state=0)]
        for m in self.models:
            m.fit(X, y, sample_weight=w)
        return self

    def predict(self, rows):
        X = rows[self.columns].fillna(self.middle)
        change = np.mean([m.predict(X) for m in self.models], axis=0)
        return np.exp(change) * rows[self.start].to_numpy()


# ---------------------------------------------------------------- honest tests

def tasks(table, weather_end):
    """Every test is an independent task, so many machines can share them.

    own|month          learn from everything BEFORE the month, then forecast the month
    hidden|city|start  the same, but the city's own sensors are hidden from the model
    """
    end = min(pd.Timestamp(weather_end), table.index[-1])
    out = [f"own|{m:%Y-%m-%d}" for m in pd.date_range(FIRST_TEST, end, freq="MS")]
    for start in pd.date_range(FIRST_TEST, end, freq="3MS"):
        stop = start + pd.DateOffset(months=3)
        here = [c for c in CITIES if table[c].loc[start:stop].notna().sum() >= 200]
        for city in here:  # the same distance rule as on the live website
            if any(c != city and DIST[city][c] <= FAR_KM for c in here):
                out.append(f"hidden|{city}|{start:%Y-%m-%d}")
    return out


def run_task(name, table, weather):
    """Do one test. Returns [time, city, real, forecast, same as today, satellite, nearby]."""
    kind, *rest = name.split("|")
    start = pd.Timestamp(rest[-1])
    stop = start + pd.DateOffset(months=1 if kind == "own" else 3)
    gap = start - pd.Timedelta(hours=48)     # no answer from the test month can leak back
    if kind == "own":
        rows = dataset(table, weather).dropna(subset=["own_24"])
        test = rows[(rows["time"] >= start) & (rows["time"] < stop)]
        train = rows[rows["time"] < gap]
    else:
        city = rest[0]
        rows = dataset(table, weather, hide=(city,))
        test = rows[(rows["city"] == city) & (rows["time"] >= start) & (rows["time"] < stop)]
        train = rows[(rows["city"] != city) & (rows["time"] < gap)]
    if len(test) == 0 or train["city"].nunique() < 4:
        return []
    said = RealAir(kind).fit(train).predict(test)
    return [[f"{t:%Y-%m-%dT%H}", c, round(a, 1), round(float(p), 1),
             None if np.isnan(o) else round(o, 1), round(s, 1), round(n, 1)]
            for t, c, a, p, o, s, n in zip(test["time"], test["city"], test["answer"], said,
                                           test["own_24"], test["sat_pm2_5"], test["near_24"])]


def _error(real, said):
    ok = said.notna()
    return round(float(np.sqrt(((said[ok] - real[ok]) ** 2).mean())), 1)


def _smog(real, said):
    yes, no = real > SMOG, real <= SMOG
    return {"caught": round(100 * float((said[yes] > SMOG).mean())),
            "false_alarms": round(100 * float((said[no] > SMOG).mean()))}


def honest_range(f):
    """How far off are the forecasts? The middle 80% of the past errors.

    Checked fairly: each month uses only the errors of EARLIER months, and then
    we count how often the real value was inside the range.
    """
    f = f.assign(off=np.log(f["real"] / f["said"]), month=f["time"].str[:7])
    inside = []
    for m in sorted(f["month"].unique())[3:]:
        low, high = f.loc[f["month"] < m, "off"].quantile([0.1, 0.9])
        inside += list(f.loc[f["month"] == m, "off"].between(low, high))
    low, high = f["off"].quantile([0.1, 0.9])
    return {"low": round(float(np.exp(low)), 3), "high": round(float(np.exp(high)), 3),
            "inside_percent": round(100 * float(np.mean(inside))) if inside else None}


def score(results):
    """Put the answers of all tasks together. `results` = {task name: rows}."""
    names = ["time", "city", "real", "said", "today", "satellite", "nearby"]
    out = {}
    for kind in ("own", "hidden"):
        rows = [r for k in sorted(results) if k.startswith(kind) for r in results[k]]
        f = pd.DataFrame(rows, columns=names).astype({n: float for n in names[2:]})
        methods = ["said", "satellite", "nearby"] + (["today"] if kind == "own" else [])
        out[kind] = {
            "forecasts": len(f), "from": f["time"].min(), "to": f["time"].max(),
            "error": {m: _error(f["real"], f[m]) for m in methods},
            "smog": {m: _smog(f["real"], f[m]) for m in methods},
            "range": honest_range(f),
            "cities": [{"id": c, "forecasts": len(g), **{m: _error(g["real"], g[m]) for m in methods}}
                       for c, g in f.groupby("city")]}
    return out


# ---------------------------------------------------------------- the live website

BREAKS = [(0, 9, 0, 50), (9, 35.4, 50, 100), (35.4, 55.4, 100, 150), (55.4, 125.4, 150, 200),
          (125.4, 225.4, 200, 300), (225.4, 325.4, 300, 500)]


def to_aqi(pm):
    """The official US formula for a 24-hour PM2.5 average (2024 version)."""
    for low, high, a, b in BREAKS:
        if pm <= high:
            return round(a + (pm - low) / (high - low) * (b - a))
    return 500


def _wind_from(row, city, working):
    """The wind of the next 24 hours, and the nearest city with sensors it blows from."""
    if "wind_next_u" not in row or row[["wind_next_u", "wind_next_v"]].isna().any().any():
        return None
    u, v = float(row["wind_next_u"].iloc[0]), float(row["wind_next_v"].iloc[0])
    comes_from = float(np.degrees(np.arctan2(u, v)) % 360)
    behind = [c for c in working if c != city and DIST[city][c] <= FAR_KM
              and np.cos(np.radians(wind.BEARING[city][c] - comes_from)) > 0.8]
    return {"from": round(comes_from), "speed": round(float(np.hypot(u, v)), 1),
            "city": min(behind, key=lambda c: DIST[city][c], default=None)}


def live(table, weather, bundle, now, counts=None):
    """Forecast the next 24 hours for every city from the newest sensor readings."""
    rows = features(table, weather)
    rows = rows[rows["time"] == table.index[-1]].set_index("city")
    s = table.asfreq("3h").tail(DAY)
    working = [c for c in table if s[c].notna().sum() >= ENOUGH]
    out = {}
    for city in weather:
        kind = "own" if city in working else "hidden"
        nearest = min((c for c in working if c != city), key=lambda c: DIST[city][c], default=None)
        if kind == "hidden" and (nearest is None or DIST[city][nearest] > FAR_KM):
            out[city] = {"source": "none", "nearest": nearest,
                         "km": round(DIST[city][nearest]) if nearest else None}
            continue
        row = rows.loc[[city]].copy()
        if kind == "own" and row["near_24"].isna().all():
            # No other city is sending data. The city's own sensors are enough for a forecast.
            for near, own in (("near_24", "own_24"), ("near_6", "own_6"), ("near_before", "own_before")):
                row[near] = row[own]
        if row[["sat_pm2_5", "near_24"]].isna().any().any():
            continue
        pm = float(bundle[kind].predict(row)[0])
        band = bundle["range"][kind]
        today = float(row["own_24" if kind == "own" else "near_24"].iloc[0])
        out[city] = {
            "source": kind, "time": f"{table.index[-1]:%Y-%m-%dT%H:%M:%S}Z",
            "today": round(today) if kind == "own" else None,
            "pm": round(pm), "low": round(pm * band["low"]), "high": round(pm * band["high"]),
            "aqi": to_aqi(pm), "smog": bool(pm > SMOG),
            "sensors": (counts or {}).get(city), "nearest": nearest,
            "km": round(DIST[city][nearest]) if nearest else None,
            "satellite": round(float(row["sat_pm2_5"].iloc[0])),
            "wind": _wind_from(row, city, working)}
    return out
