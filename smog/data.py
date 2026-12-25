"""Download air quality + weather data and turn it into features."""
import io
import os
import time
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import requests

from smog.config import (AIR_VARS, AQI_MAX, CITIES, DELAY_DAYS, HISTORY_DAYS, HORIZON,
                         TARGET, WEATHER_VARS)

AIR_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"
WEATHER_URL = "https://archive-api.open-meteo.com/v1/archive"
FORECAST_URL = "https://previous-runs-api.open-meteo.com/v1/forecast"


def _get_hourly(url, city, variables, start, end, tries=4):
    lat, lon = CITIES[city]
    params = {"latitude": lat, "longitude": lon, "hourly": ",".join(variables),
              "start_date": str(start), "end_date": str(end), "timezone": "GMT"}
    for attempt in range(tries):
        try:
            r = requests.get(url, params=params, timeout=60)
            r.raise_for_status()
            hourly = pd.DataFrame(r.json()["hourly"])
            hourly["time"] = pd.to_datetime(hourly["time"])
            return hourly.set_index("time")
        except requests.RequestException:
            if attempt == tries - 1:
                raise
            time.sleep(15 * (attempt + 1))  # wait longer after each failure


OVERLAP_DAYS = 4  # fetch the last days again, because new values can be corrected


def saved_data(city):
    """The data we already downloaded in an earlier run (kept with the live models)."""
    repo = os.environ.get("GITHUB_REPOSITORY")
    if not repo:
        return None
    url = f"https://github.com/{repo}/releases/download/production/{city}.data.csv.gz"
    try:
        r = requests.get(url, timeout=60)
        if r.status_code == 404:
            return None  # first run for this city
        r.raise_for_status()
        return pd.read_csv(io.BytesIO(r.content), compression="gzip",
                           index_col="time", parse_dates=["time"])
    except Exception as e:  # then we simply download everything again
        print(f"::warning::Saved data for {city} could not be used: {type(e).__name__}")
        return None


def download(city):
    """Real hourly data for one city. Only the days we do not have yet are downloaded.

    The free data service limits how much one machine may ask for per minute.
    Asking for 3 years for every city made the machines wait for minutes.
    """
    end = datetime.now(timezone.utc).date() - timedelta(days=DELAY_DAYS)
    first = end - timedelta(days=HISTORY_DAYS)
    old = saved_data(city)
    start = first
    if old is not None and set(AIR_VARS + WEATHER_VARS) <= set(old) and len(old) > 24 * 365:
        start = max(first, old.index[-1].date() - timedelta(days=OVERLAP_DAYS))
    if start > first and old.index[-1].date() >= end:
        print(f"{city}: nothing new since the last run", flush=True)
        return old.loc[str(first):]
    try:
        new = _download(city, start, end)
    except requests.RequestException as e:
        # The free service is busy. Data that is at most two weeks older is still fine.
        if start == first or (end - old.index[-1].date()).days > 14:
            raise
        print(f"::warning::{city}: the data service is busy ({type(e).__name__}), using the saved data")
        return old.loc[str(first):]
    if start > first:
        missing = [c for c in old if c not in new]
        if missing:  # e.g. no weather forecasts today: start again with everything
            new, start = _download(city, first, end), first
    if start > first:
        new = pd.concat([old.loc[old.index < new.index[0], list(new)], new])
        new = new.loc[str(first):]
    new = new[~new.index.duplicated(keep="last")]
    new[TARGET] = new[TARGET].clip(upper=AQI_MAX)
    print(f"{city}: downloaded {(end - start).days + 1} days, using {len(new)} hours", flush=True)
    return new


def _download(city, start, end):
    air = _get_hourly(AIR_URL, city, AIR_VARS, start, end)
    weather = _get_hourly(WEATHER_URL, city, WEATHER_VARS, start, end)
    df = air.join(weather, how="inner")
    try:
        return df.join(download_forecasts(city, start, end))
    except Exception as e:  # training still works without the forecasts
        print(f"::warning::No weather forecasts for {city}: {e}")
        return df


def download_forecasts(city, start, end):
    """What the forecast said 24 hours BEFORE each hour.

    We must not train on tomorrow's real weather, because nobody knows it when
    making a prediction. These are the forecasts people really had.
    """
    names = [f"{v}_previous_day1" for v in WEATHER_VARS]
    fc = _get_hourly(FORECAST_URL, city, names, start, end)
    fc.columns = [f"fc_{v}" for v in WEATHER_VARS]
    good = [c for c in fc if fc[c].notna().mean() > 0.7]
    if not good:
        raise ValueError("forecast data is empty")
    return fc[good].astype(float)


def fake_data(days=200, seed=0):
    """Made-up data. Used ONLY for automatic tests and speed tests."""
    rng = np.random.default_rng(seed)
    t = pd.date_range("2024-01-01", periods=days * 24, freq="h", name="time")
    n = len(t)
    noise = np.zeros(n)
    for i in range(1, n):
        noise[i] = 0.97 * noise[i - 1] + rng.normal(0, 5)
    aqi = np.clip(150 + 30 * np.sin(2 * np.pi * t.hour / 24) + noise, 5, 500)
    df = pd.DataFrame(index=t)
    df["us_aqi"] = aqi
    df["pm2_5"] = aqi * 0.5 + rng.normal(0, 3, n)
    df["pm10"] = aqi * 0.9 + rng.normal(0, 6, n)
    df["nitrogen_dioxide"] = rng.gamma(4, 8, n)
    df["ozone"] = rng.gamma(5, 10, n)
    df["temperature_2m"] = 25 + 8 * np.sin(2 * np.pi * (t.hour - 9) / 24)
    df["relative_humidity_2m"] = rng.uniform(20, 95, n)
    df["wind_speed_10m"] = rng.gamma(2, 4, n)
    df["surface_pressure"] = rng.normal(990, 5, n)
    df["precipitation"] = rng.exponential(0.1, n)
    for v in WEATHER_VARS:
        df[f"fc_{v}"] = df[v] + rng.normal(0, 1, n)
    return df


def make_features(df):
    """Features use only what is known now, including the forecast for tomorrow."""
    df = df.asfreq("h").ffill(limit=3)
    X = df[AIR_VARS + WEATHER_VARS].copy()
    for lag in (1, 3, 6, 12, 24, 48, 72):
        X[f"aqi_lag_{lag}"] = df[TARGET].shift(lag)
    for window in (6, 24, 72):
        X[f"aqi_mean_{window}"] = df[TARGET].rolling(window).mean()
    X["aqi_std_24"] = df[TARGET].rolling(24).std()
    X["hour_sin"] = np.sin(2 * np.pi * df.index.hour / 24)
    X["hour_cos"] = np.cos(2 * np.pi * df.index.hour / 24)
    X["year_sin"] = np.sin(2 * np.pi * df.index.dayofyear / 365.25)
    X["year_cos"] = np.cos(2 * np.pi * df.index.dayofyear / 365.25)
    X["weekday"] = df.index.dayofweek
    for c in [c for c in df if c.startswith("fc_")]:
        # The row for "now" gets the forecast FOR tomorrow, issued today.
        X[f"tomorrow_{c[3:]}"] = df[c].shift(-HORIZON)
    return X


def make_dataset(df):
    X = make_features(df)
    y = df[TARGET].asfreq("h").shift(-HORIZON).rename("target")
    both = X.join(y).dropna()
    return both.drop(columns="target"), both["target"]
