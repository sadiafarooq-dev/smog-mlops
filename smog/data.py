"""Download air quality + weather data and turn it into features."""
import time
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import requests

from smog.config import (AIR_VARS, CITIES, DELAY_DAYS, HISTORY_DAYS, HORIZON,
                         TARGET, WEATHER_VARS)

AIR_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"
WEATHER_URL = "https://archive-api.open-meteo.com/v1/archive"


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


def download(city):
    """Real hourly data for one city."""
    end = datetime.now(timezone.utc).date() - timedelta(days=DELAY_DAYS)
    start = end - timedelta(days=HISTORY_DAYS)
    air = _get_hourly(AIR_URL, city, AIR_VARS, start, end)
    weather = _get_hourly(WEATHER_URL, city, WEATHER_VARS, start, end)
    return air.join(weather, how="inner")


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
    return df


def make_features(df):
    """Features use only the present and the past, never the future."""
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
    return X


def make_dataset(df):
    X = make_features(df)
    y = df[TARGET].asfreq("h").shift(-HORIZON).rename("target")
    both = X.join(y).dropna()
    return both.drop(columns="target"), both["target"]
