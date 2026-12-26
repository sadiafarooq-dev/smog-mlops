"""Make live predictions with the models that passed the quality gate."""
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import requests

from smog.calibrate import correct
from smog.config import (AIR_VARS, AQI_MAX, CITIES, HORIZON, TARGET, WEATHER_VARS,
                         city_name)
from smog.data import AIR_URL, make_features
from smog.explain import for_website

VERSION = 5  # change this when the format of the predictions changes
LIVE_WEATHER_URL = "https://api.open-meteo.com/v1/forecast"


def _all_cities(url, variables, past_days, forecast_days):
    """One request for all cities, so we stay far below the free limits."""
    r = requests.get(url, timeout=20, params={
        "latitude": ",".join(str(c[0]) for c in CITIES.values()),
        "longitude": ",".join(str(c[1]) for c in CITIES.values()),
        "hourly": ",".join(variables), "timezone": "GMT",
        "past_days": past_days, "forecast_days": forecast_days})
    r.raise_for_status()
    out = {}
    for city, item in zip(CITIES, r.json(), strict=True):
        df = pd.DataFrame(item["hourly"])
        df["time"] = pd.to_datetime(df["time"])
        out[city] = df.set_index("time").astype(float)
    return out


def live_data():
    air = _all_cities(AIR_URL, AIR_VARS, 7, 1)
    weather = _all_cities(LIVE_WEATHER_URL, [*WEATHER_VARS, "wind_direction_10m"], 7, 3)
    result = {}
    for city in CITIES:
        w = weather[city]
        fc = w.rename(columns={v: f"fc_{v}" for v in w})
        result[city] = w.join(fc).join(air[city])
        result[city][TARGET] = result[city][TARGET].clip(upper=AQI_MAX)
    return result


def predict_city(city, df, bundle, report, calibration=None, now=None):
    """Forecast every one of the next 24 hours, and keep the last 48 for the chart."""
    now = pd.Timestamp(now or datetime.now(timezone.utc).replace(tzinfo=None)).floor("h")
    known = df.loc[:now, TARGET].dropna()
    if known.empty or now - known.index[-1] > pd.Timedelta(hours=6):
        raise ValueError("no recent air data")
    now = known.index[-1]

    X = make_features(df)
    X = X.loc[now - pd.Timedelta(hours=HORIZON - 1): now, bundle["features"]].ffill()
    if len(X) != HORIZON or X.isna().any().any():
        raise ValueError("some inputs are missing")
    # The row for hour t predicts hour t + 24.
    raw = bundle["model"].predict(X)
    newest = 0.0
    errors = [round(report["test"]["rmse"])] * HORIZON
    if calibration:
        # What did the model say yesterday about this hour? Pass on its error.
        then = make_features(df).loc[[now - pd.Timedelta(hours=HORIZON)], bundle["features"]]
        if not then.isna().any().any():
            error_now = known.iloc[-1] - bundle["model"].predict(then)[0]
            corrected = correct(raw, error_now, calibration["fade"])
            newest = float(corrected[-1] - raw[-1])
            raw = corrected
            errors = [round(e) for e in calibration["error_by_hour"]]
    values = np.clip(raw, 0, AQI_MAX).round().astype(int).tolist()
    times = [(t + pd.Timedelta(hours=HORIZON)).isoformat() + "Z" for t in X.index]
    why, unusual = None, []
    if calibration and "background" in calibration:
        b = calibration["background"]
        why = for_website(bundle["model"], X.tail(1), pd.DataFrame(b["rows"], columns=b["columns"]))
        if abs(newest) >= 1:
            why["reasons"].append({"group": "newest", "effect": round(newest)})
    if calibration and "ranges" in calibration:
        # Is anything outside what the model has normally seen?
        for c, (low, high) in calibration["ranges"].items():
            v = float(X[c].iloc[-1])
            if v < low or v > high:
                unusual.append({"input": c, "value": round(v, 1), "low": low, "high": high})
    # Smoke is mostly fine dust. When coarse dust is far higher, it is probably desert dust.
    fine, coarse = df.loc[now, "pm2_5"], df.loc[now, "pm10"]
    dust = bool(coarse > 150 and fine < 0.35 * coarse)
    past = known.tail(48)
    peak = int(np.argmax(values))
    lat, lon = CITIES[city]
    base, test = report["baseline_test"]["rmse"], report["test"]["rmse"]
    return {
        "id": city, "name": city_name(city), "lat": lat, "lon": lon,
        "now": {"time": now.isoformat() + "Z", "aqi": int(round(known.iloc[-1]))},
        "tomorrow": {"time": times[-1], "aqi": values[-1]},
        "peak": {"time": times[peak], "aqi": values[peak]},
        "past": {"times": [t.isoformat() + "Z" for t in past.index],
                 "aqi": past.round().astype(int).tolist()},
        "forecast": {"times": times, "aqi": values, "error": errors},
        "why": why, "dust": dust, "unusual": unusual,
        "model": {"name": report["best_model"], "typical_error": round(test),
                  "better_than_guess_percent": round(100 * (1 - test / base)),
                  "trained_at": report["trained_at"], "trained_until": report["data_to"]},
    }


def predict_all(data, load_model, now=None):
    """A problem in one city must not take down the others."""
    cities, problems = [], {}
    for city in CITIES:
        try:
            cities.append(predict_city(city, data[city], *load_model(city), now=now))
        except Exception as e:
            problems[city] = f"{type(e).__name__}: {e}"
            print("could not predict", city, problems[city])
    if not cities:
        raise RuntimeError(f"no city could be predicted: {problems}")
    return {"version": VERSION, "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "cities": cities, "problems": problems}
