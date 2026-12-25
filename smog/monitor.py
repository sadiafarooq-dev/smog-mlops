"""Check old forecasts against what really happened."""
from datetime import datetime, timedelta, timezone

import numpy as np

KEEP_HOURS = 14 * 24
SCORE_HOURS = 7 * 24
ENOUGH = 24            # hours needed before we judge a city
TOO_HIGH = 1.5         # warn when the live error is 1.5 times the tested error


def key(t):
    return t.strftime("%Y-%m-%dT%H")


def parse(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(timezone.utc)


def update(records, data, read_forecast):
    """Add every finished hour that has not been checked yet.

    records: {"2026-12-25T08": {"lahore": [actual, said 24 h before, said 6 h before,
                                           value 24 h before]}}
    """
    files = {}

    def old(hour):
        if hour not in files:
            try:
                files[hour] = {c["id"]: c for c in read_forecast(hour)["cities"]}
            except Exception:
                files[hour] = {}
        return files[hour]

    def said(city, target, lead):
        c = old(key(target - timedelta(hours=lead))).get(city)
        if not c:
            return None, None
        for t, v in zip(c["forecast"]["times"], c["forecast"]["aqi"]):
            if parse(t) == target:
                return v, c["now"]["aqi"]
        return None, None

    for c in data["cities"]:
        for t, actual in zip(c["past"]["times"], c["past"]["aqi"]):
            target = parse(t)
            hour = records.setdefault(key(target), {})
            have = hour.get(c["id"])
            if have and have[1] is not None and have[2] is not None:
                continue
            p24, yesterday = said(c["id"], target, 24)
            p6, _ = said(c["id"], target, 6)
            if p24 is not None or p6 is not None:
                hour[c["id"]] = [actual, p24, p6, yesterday]
    limit = key(datetime.now(timezone.utc) - timedelta(hours=KEEP_HOURS))
    return {h: v for h, v in sorted(records.items()) if v and h >= limit}


def rmse(pairs):
    if not pairs:
        return None
    a = np.array(pairs, float)
    return round(float(np.sqrt(np.mean((a[:, 0] - a[:, 1]) ** 2))), 1)


def report(records, data):
    hours = sorted(records)[-SCORE_HOURS:]
    cities, all24, all6, guess, expected = [], [], [], [], []
    for c in data["cities"]:
        rows = [(h, records[h][c["id"]]) for h in hours if c["id"] in records[h]]
        p24 = [(r[0], r[1]) for _, r in rows if r[1] is not None]
        p6 = [(r[0], r[2]) for _, r in rows if r[2] is not None]
        g = [(r[0], r[3]) for _, r in rows if r[1] is not None and r[3] is not None]
        live, tested = rmse(p24), c["model"]["typical_error"]
        status = "collecting"
        if len(p24) >= ENOUGH:
            status = "warning" if live > TOO_HIGH * tested else "good"
        all24 += p24
        all6 += p6
        guess += g
        if p24:
            expected += [tested ** 2] * len(p24)
        cities.append({"id": c["id"], "status": status, "hours": len(p24),
                       "error_24": live, "error_6": rmse(p6), "error_guess": rmse(g),
                       "tested": tested, "unusual": c.get("unusual", []),
                       "recent": [[h + ":00:00Z", r[0], r[1], r[2]] for h, r in rows[-72:]]})
    return {"generated_at": data["generated_at"], "cities": cities,
            "checks_24": len(all24), "checks_6": len(all6),
            "error_24": rmse(all24), "error_6": rmse(all6), "error_guess": rmse(guess),
            "tested": round(float(np.sqrt(np.mean(expected))), 1) if expected else None,
            "too_high": TOO_HIGH, "enough": ENOUGH,
            "warnings": [c["id"] for c in cities if c["status"] == "warning"]}
