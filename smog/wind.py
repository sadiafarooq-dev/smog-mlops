"""Does smog travel with the wind from one city to another? A fair test on real sensors.

If smog really travels, dirty air in a city that is UPWIND today should make this city
dirtier tomorrow. A dirty city DOWNWIND should matter less, because the wind carries its
air away from us. So the downwind test is our control: same cities, same days, same
model, only the wind is turned around.
"""
import io
import json
import time

import numpy as np
import pandas as pd

from smog.config import CITIES, HORIZON

FIRST = "2024-01-18"         # older weather forecasts are not available
NOW, NEXT = "wind_direction_10m", "fc_wind_direction_10m"
COLUMNS = ["up_next", "up_next_power", "up_now", "up_now_power",
           "wind_next_u", "wind_next_v", "wind_now_u", "wind_now_v"]
PAIR_KM = 300                # city pairs for the simple test


def bearing(a, b):
    """The direction from place a to place b, in degrees (0 = north, 90 = east)."""
    lat1, lon1, lat2, lon2 = map(np.radians, (*a, *b))
    y = np.sin(lon2 - lon1) * np.cos(lat2)
    x = np.cos(lat1) * np.sin(lat2) - np.sin(lat1) * np.cos(lat2) * np.cos(lon2 - lon1)
    return float(np.degrees(np.arctan2(y, x)) % 360)


BEARING = {a: {b: bearing(CITIES[a], CITIES[b]) for b in CITIES} for a in CITIES}


def average_wind(speed, direction, ahead=0):
    """The average wind of 24 hours as an arrow (u = from the east, v = from the north), km/h."""
    r = np.radians(direction)
    f = pd.DataFrame({"u": speed * np.sin(r), "v": speed * np.cos(r)})
    return f.rolling(24, min_periods=20).mean().shift(-ahead)


def upwind_weight(wind, city, other, km):
    """High when `other` lies where the wind comes from and its air can get here in a day."""
    speed = np.hypot(wind["u"], wind["v"])
    comes_from = np.arctan2(wind["u"], wind["v"])
    facing = np.cos(comes_from - np.radians(BEARING[city][other])).clip(lower=0)
    return facing ** 2 * np.exp(-km / (24 * speed + 1e-6)) * 100 / km


def add_columns(x, day, city, d, others, distance, sign=1):
    """Smog in the cities the wind comes from, compared with this city. sign=-1: the control."""
    for name, speed, direction, ahead in (("next", "fc_wind_speed_10m", NEXT, HORIZON),
                                          ("now", "wind_speed_10m", NOW, 0)):
        w = average_wind(d[speed], d[direction], ahead).reindex(x.index)
        x[f"wind_{name}_u"], x[f"wind_{name}_v"] = w["u"], w["v"]
        total, power = 0.0, 0.0
        for k in others:
            v = day[k]
            weight = upwind_weight(w * sign, city, k, distance[city][k]).where(v.notna(), 0).fillna(0)
            total = total + weight * np.log(v).fillna(0)
            power = power + weight
        x[f"up_{name}"] = np.log(np.exp(total / power.where(power > 1e-3)) / x["own_24"])
        x[f"up_{name}_power"] = power


# ------------------------------------------------------------------ data

def update(read, write, pause=6, tries=4, most_minutes=15):
    """Wind directions for every city. If the free service gets busy, we keep what we have
    and the next run continues from there."""
    from datetime import datetime, timedelta, timezone

    from smog.config import DELAY_DAYS
    from smog.data import FORECAST_URL, WEATHER_URL, _get_hourly
    end = datetime.now(timezone.utc).date() - timedelta(days=DELAY_DAYS)
    saved = read("wind.csv.gz")
    table = (pd.read_csv(io.BytesIO(saved), compression="gzip", index_col="time", parse_dates=["time"])
             if saved else pd.DataFrame())
    asked, failed, begin = 0, 0, time.time()
    for city in CITIES:
        have = table[f"{city}|now"].dropna() if f"{city}|now" in table else []
        start = pd.Timestamp(FIRST).date()
        if len(have):
            start = max(start, have.index[-1].date() - timedelta(days=3))
            if have.index[-1].date() >= end:
                continue
        if failed >= 2 or time.time() - begin > 60 * most_minutes:
            print("::warning::the wind download will continue in the next run")
            break
        try:
            a = _get_hourly(WEATHER_URL, city, [NOW], start, end, tries)
            time.sleep(pause)
            b = _get_hourly(FORECAST_URL, city, [f"{NOW}_previous_day1"], start, end, tries)
            time.sleep(pause)
        except Exception as e:
            print(f"::warning::no new wind for {city}: {type(e).__name__}", flush=True)
            failed += 1
            continue
        new = pd.DataFrame({f"{city}|now": a.iloc[:, 0], f"{city}|next": b.iloc[:, 0]}).astype(float)
        table = new.combine_first(table) if len(table) else new
        asked, failed = asked + 1, 0
        if asked % 5 == 0:
            _save(table, write)
        print("wind:", city, len(new), "hours", flush=True)
    if asked:
        _save(table, write)
    return table


def _save(table, write):
    f = io.BytesIO()
    table.sort_index().round(0).to_csv(f, index_label="time", compression="gzip")
    write("wind.csv.gz", f.getvalue())


def join(weather, table):
    """Add the two wind directions to the weather of every city that has them."""
    out = {}
    for c, d in weather.items():
        if f"{c}|now" in table:
            d = d.assign(**{NOW: table[f"{c}|now"].reindex(d.index), NEXT: table[f"{c}|next"].reindex(d.index)})
        out[c] = d
    return out


# ------------------------------------------------------------------ the two tests

def _interval(values):
    return [round(float(v), 1) for v in np.percentile(values, [2.5, 97.5])]


def pairs_test(table, weather, draws=500, seed=0):
    """No machine learning. How strongly does tomorrow's air here follow a neighbour city?

    Slope of (tomorrow here - today here) against (today there - today here), on days when
    the neighbour was upwind and on days when it was downwind. Only the DIFFERENCE between
    the two shows travelling smog: some link exists anyway, because weather is shared.
    """
    from smog import realair
    s = np.log(table.asfreq("3h").rolling(realair.DAY, min_periods=realair.ENOUGH).mean())
    s = s[s.index.hour == 0]
    rows = []
    for c, d in weather.items():
        if NEXT not in d or s[c].notna().sum() < 60:
            continue
        w = average_wind(d["fc_wind_speed_10m"], d[NEXT], HORIZON).reindex(s.index)
        speed = np.hypot(w["u"], w["v"])
        change = s[c].shift(-1) - s[c]
        for k in s:
            if k == c or realair.DIST[c][k] > PAIR_KM or s[k].notna().sum() < 60:
                continue
            facing = np.cos(np.arctan2(w["u"], w["v"]) - np.radians(BEARING[c][k]))
            f = pd.DataFrame({"y": change, "x": s[k] - s[c], "facing": facing, "speed": speed}).dropna()
            # Remove what is always true for this pair, for example a city that is always dirtier.
            f[["y", "x"]] -= f[["y", "x"]].mean()
            rows.append(f[f["speed"] >= 3])
    f = pd.concat(rows)
    f["week"] = f.index.to_period("W").astype(str)
    out = {"pairs": len(rows)}
    sums = {}
    for name, part in (("upwind", f[f["facing"] > 0.7]), ("downwind", f[f["facing"] < -0.7])):
        g = part.assign(xy=part["x"] * part["y"], xx=part["x"] ** 2).groupby("week")[["xy", "xx"]].sum()
        sums[name] = g
        out[name] = {"days": len(part), "follows_percent": round(100 * float(g["xy"].sum() / g["xx"].sum()), 1)}
    weeks = sorted(set(sums["upwind"].index) | set(sums["downwind"].index))
    a = [sums[n].reindex(weeks).fillna(0).to_numpy() for n in ("upwind", "downwind")]
    rng = np.random.default_rng(seed)
    slopes = []
    for _ in range(draws):       # draw whole weeks again, because neighbouring days are alike
        i = rng.integers(0, len(weeks), len(weeks))
        slopes.append([100 * m[i, 0].sum() / m[i, 1].sum() for m in a])
    slopes = np.array(slopes)
    out["upwind"]["range"], out["downwind"]["range"] = _interval(slopes[:, 0]), _interval(slopes[:, 1])
    out["difference_range"] = _interval(slopes[:, 0] - slopes[:, 1])
    out["travels"] = out["difference_range"][0] > 0
    return out


def _month(kind, start, rows, extra):
    from smog import realair
    start = pd.Timestamp(start)
    test = rows[(rows["time"] >= start) & (rows["time"] < start + pd.DateOffset(months=1))]
    train = rows[rows["time"] < start - pd.Timedelta(hours=48)]
    if not len(test):
        return None
    said = realair.RealAir("own", extra).fit(train).predict(test)
    return test[["time", "city", "answer", "own_24"]].assign(said=said, kind=kind)


def forecast_test(table, weather, workers=-1, draws=500, seed=0):
    """Do the forecasts get better with the wind? Learn from the past, test on each next month."""
    from joblib import Parallel, delayed

    from smog import realair
    end = min(table.index[-1], min(d.index[-1] for d in weather.values()))
    months = pd.date_range(realair.FIRST_TEST, end, freq="MS")
    kinds = {}
    for kind, sign in (("upwind", 1), ("downwind", -1)):
        kinds[kind] = realair.dataset(table, weather, sign=sign).dropna(subset=["own_24"])
    todo = [("without", m, kinds["upwind"], []) for m in months]
    todo += [(k, m, kinds[k], COLUMNS) for k in kinds for m in months]
    f = pd.concat([r for r in Parallel(workers)(delayed(_month)(*t) for t in todo) if r is not None])
    f["off"] = (f["said"] - f["answer"]) ** 2
    out = {"forecasts": int((f["kind"] == "without").sum()),
           "error": {k: round(float(np.sqrt(g["off"].mean())), 2) for k, g in f.groupby("kind")}}
    g = f.assign(week=f["time"].dt.to_period("W").astype(str)).groupby(["week", "kind"])["off"].sum().unstack()
    a, rng, gain = g.to_numpy(), np.random.default_rng(seed), []
    col = {k: i for i, k in enumerate(g)}
    for _ in range(draws):
        s = a[rng.integers(0, len(a), len(a))].sum(axis=0)
        gain.append([100 * (1 - np.sqrt(s[col["upwind"]] / s[col[k]])) for k in ("without", "downwind")])
    gain = np.array(gain)
    e = out["error"]
    out["better_percent"] = round(100 * (1 - e["upwind"] / e["without"]), 1)
    out["better_range"] = _interval(gain[:, 0])
    out["better_than_control_range"] = _interval(gain[:, 1])
    out["helps"] = out["better_range"][0] > 0
    best = f[f["kind"] == "upwind"].rename(columns={"answer": "real"})
    out["range"] = realair.honest_range(best.assign(time=best["time"].dt.strftime("%Y-%m-%dT%H")))
    return out


def run(table, weather):
    start = time.time()
    result = {"measured": time.strftime("%Y-%m-%d"), "pairs": pairs_test(table, weather),
              "forecast": forecast_test(table, weather)}
    result["seconds"] = round(time.time() - start)
    print("wind test:", json.dumps(result), flush=True)
    return result
