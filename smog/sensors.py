"""REAL air sensors on the ground in Pakistan (PM2.5, every 3 hours).

Source: Pakistan Air Quality Initiative (PAQI), hawanama.org open data, CC BY 4.0.
History until 4 December 2026: data/sensors.csv.gz, made from the public archive of
the smog-replay project (PAQI, US embassy monitors through AirNow, OpenAQ).
Everything after that comes from the open data service. It is free and needs no key.
"""
import time
from pathlib import Path

import numpy as np
import pandas as pd
import requests

from smog.config import CITIES

URL = "https://hawanama.org/api/v1/open/forecast/hourly/"
SEED = Path(__file__).parents[1] / "data" / "sensors.csv.gz"
RADIUS_KM = 25     # a sensor belongs to a city when it is this close
STEP = pd.Timedelta(hours=3)
FRESH_H = 3        # one report every 3 hours, so a reading up to 3 hours old still belongs to it
STUCK = 985        # monitors show this value when they are broken


def km(a, b):
    """Distance between two places on Earth."""
    lat1, lon1, lat2, lon2 = map(np.radians, (*a, *b))
    h = np.sin((lat1 - lat2) / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin((lon1 - lon2) / 2) ** 2
    return float(12742 * np.arcsin(np.sqrt(h)))


def city_values(run):
    """The middle (median) of all fresh sensors in each city, and how many there were."""
    found = {}
    for s in run["stations"]:
        v, age = s.get("last_obs"), s.get("obs_age_h")
        if v is None or age is None or age > FRESH_H or not 0 < v < STUCK:
            continue
        here = (s["latitude"], s["longitude"])
        city = min(CITIES, key=lambda c: km(CITIES[c], here))
        if km(CITIES[city], here) <= RADIUS_KM:
            found.setdefault(city, []).append(float(v))
    return {c: (round(float(np.median(v)), 1), len(v)) for c, v in found.items()}


def get_run(when=None, timeout=30):
    """One 3-hourly report with the newest reading of every sensor. None if it is missing."""
    name = "latest" if when is None else when.strftime("%Y%m%dT%H")
    r = requests.get(URL + name, timeout=timeout)
    if r.status_code == 404:
        return None
    r.raise_for_status()
    return r.json()


def run_time(run):
    return pd.Timestamp(run["init_time"]).tz_convert("UTC").tz_localize(None)


def read_table(source=SEED):
    df = pd.read_csv(source, index_col="time", parse_dates=["time"], compression="gzip")
    return df.reindex(columns=list(CITIES)).astype(float)


def add_missing(table, until=None, most=400, pause=0.6, fetch=get_run):
    """Ask only for the reports we do not have yet, slowly, to respect the free service."""
    until = pd.Timestamp(until or pd.Timestamp.now("UTC").tz_localize(None)).floor("3h")
    start = max(table.index[-1] + STEP, until - most * STEP)
    rows = {}
    for t in pd.date_range(start, until, freq=STEP):
        try:
            run = fetch(t)
        except requests.RequestException as e:
            print(f"::warning::sensor report {t} failed: {type(e).__name__}")
            break  # the next run of the program continues from here
        if run:
            rows[t] = {c: v for c, (v, _) in city_values(run).items()}
        time.sleep(pause)
    print(f"sensors: {len(rows)} new reports", flush=True)
    if not rows:
        return table
    new = pd.DataFrame.from_dict(rows, orient="index").reindex(columns=list(CITIES)).astype(float)
    new.index.name = "time"
    return pd.concat([table, new])
