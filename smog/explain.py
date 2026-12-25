"""Why does the model expect this value?  (Shapley values for groups of inputs)

We compare tomorrow with a set of ordinary past hours. Every input group is
switched between "as it is now" and "as in an ordinary hour", in every possible
combination, and we measure how the forecast changes. The effects always add up:

    ordinary forecast + all effects = this forecast

This describes how the MODEL reached its answer. It does not prove what causes smog.
"""
from itertools import combinations
from math import factorial

import numpy as np
import pandas as pd

GROUPS = ("recent_smog", "other_gases", "weather_now", "wind", "rain",
          "warmth", "pressure", "season")


def group_of(column):
    if column.startswith("tomorrow_"):
        for word, group in (("wind", "wind"), ("precipitation", "rain"),
                            ("pressure", "pressure"), ("temperature", "warmth"),
                            ("humidity", "warmth")):
            if word in column:
                return group
    if column in ("nitrogen_dioxide", "ozone"):
        return "other_gases"
    if column.startswith("aqi_") or column in ("us_aqi", "pm2_5", "pm10"):
        return "recent_smog"
    if column.startswith(("hour_", "year_")) or column == "weekday":
        return "season"
    return "weather_now"


def explain(model, row, background):
    """row: the inputs now (one row). background: ordinary past hours."""
    background = background[row.columns]
    groups = [g for g in GROUPS if any(group_of(c) == g for c in row.columns)]
    n, m = len(groups), len(background)
    member = np.array([groups.index(group_of(c)) for c in row.columns])
    now, usual = row.to_numpy(float)[0], background.to_numpy(float)

    # One big table with every combination, so the model is called only once.
    on = ((np.arange(2 ** n)[:, None] >> np.arange(n)) & 1).astype(bool)
    table = np.where(on[:, member][:, None, :], now, usual[None, :, :])
    out = model.predict(pd.DataFrame(table.reshape(-1, len(row.columns)), columns=row.columns))
    value = np.asarray(out).reshape(2 ** n, m).mean(axis=1)

    effects = {}
    for i, g in enumerate(groups):
        others = [j for j in range(n) if j != i]
        total = 0.0
        for size in range(n):
            weight = factorial(size) * factorial(n - size - 1) / factorial(n)
            for combo in combinations(others, size):
                mask = sum(1 << j for j in combo)
                total += weight * (value[mask | (1 << i)] - value[mask])
        effects[g] = float(total)
    return {"usual": float(value[0]), "effects": effects}


SHOW = {"wind": "tomorrow_wind_speed_10m", "rain": "tomorrow_precipitation",
        "warmth": "tomorrow_temperature_2m", "recent_smog": "aqi_mean_24"}


def for_website(model, row, background):
    r = explain(model, row, background)
    reasons = []
    for g, effect in sorted(r["effects"].items(), key=lambda kv: -abs(kv[1])):
        item = {"group": g, "effect": round(effect)}
        if SHOW.get(g) in row:
            c = SHOW[g]
            item["value"] = round(float(row[c].iloc[0]), 1)
            item["usual"] = round(float(background[c].median()), 1)
        reasons.append(item)
    return {"usual": round(r["usual"]), "reasons": reasons}
