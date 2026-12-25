import json
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "app"))
import handler as web  # noqa: E402

from smog.config import CITIES, HORIZON
from smog.data import fake_data
from smog.predict import predict_city
from smog.train import train_city


@pytest.fixture(scope="module")
def model(tmp_path_factory):
    import joblib
    out = tmp_path_factory.mktemp("m")
    report = train_city("lahore", fake_data(60), workers=2, out=out)
    return joblib.load(out / "lahore" / "model.joblib"), report, report["calibration"]


@pytest.fixture
def site(model, monkeypatch):
    store = {}
    df = fake_data(10, seed=5)
    now = pd.Timestamp.now("UTC").tz_localize(None).floor("h")
    df.index = pd.date_range(end=now + pd.Timedelta(hours=48), periods=len(df), freq="h")

    class S3:
        def put_object(self, Key, Body, **_):
            store[Key] = Body
    monkeypatch.setattr(web, "s3", S3)
    monkeypatch.setattr(web, "read", lambda k: store[k])
    monkeypatch.setattr(web, "load_model", lambda c: model)
    monkeypatch.setattr(web, "live_data", lambda: {c: df for c in CITIES})
    monkeypatch.setattr(web, "_memory", {"data": None, "failed_at": 0.0})
    return store


def get(path):
    return web.handler({"rawPath": path}, None)


def test_forecast_covers_the_next_24_hours(model):
    df = fake_data(10)
    now = df.index[-60]
    r = predict_city("lahore", df, *model, now=now)
    t = pd.to_datetime(r["forecast"]["times"]).tz_localize(None)
    assert list(t) == list(pd.date_range(now + pd.Timedelta(hours=1), periods=HORIZON, freq="h"))
    assert r["now"]["aqi"] == round(df["us_aqi"].loc[now])


def test_prediction_ignores_future_air_values(model):
    df = fake_data(10)
    now = df.index[-60]
    before = predict_city("lahore", df, *model, now=now)
    changed = df.copy()
    changed.loc[changed.index > now, ["us_aqi", "pm2_5", "pm10"]] = 9999
    assert predict_city("lahore", changed, *model, now=now)["forecast"] == before["forecast"]


def test_newest_reading_corrects_the_first_hours_most(model):
    df = fake_data(10)
    now = df.index[-60]
    bundle, report, _ = model
    df.loc[now, "us_aqi"] += 80  # smog suddenly rises, which yesterday's data could not show
    plain = predict_city("lahore", df, bundle, report, now=now)["forecast"]["aqi"]
    cal = {"fade": 0.8, "error_by_hour": [5] * 24}
    fixed = predict_city("lahore", df, bundle, report, cal, now=now)["forecast"]["aqi"]
    moved = [abs(a - b) for a, b in zip(plain, fixed)]
    assert moved[0] > 20 and moved[0] >= moved[6] >= moved[-1] and moved[-1] <= 1


def test_calibration_learns_how_fast_errors_fade():
    import numpy as np
    from smog.calibrate import calibrate
    rng = np.random.default_rng(0)
    r = np.zeros(8000)
    for i in range(1, len(r)):
        r[i] = 0.9 * r[i - 1] + rng.normal()
    c = calibrate(r[:4000], r[4000:])
    assert abs(c["fade"] - 0.9) < 0.03
    assert c["first_6_hours_after"] < c["first_6_hours_before"]
    assert calibrate(rng.normal(size=4000), rng.normal(size=4000))["fade"] < 0.2


def test_pages(site):
    assert "Pakistan" in get("/")["body"]
    data = json.loads(get("/api/forecast")["body"])
    assert len(data["cities"]) == 10
    assert json.loads(get("/api/health")["body"])["ok"]
    assert get("/nothing")["statusCode"] == 404
    assert "predictions/latest.json" in site


def test_old_predictions_are_shown_when_the_data_source_fails(site, monkeypatch):
    web.handler({"source": "aws.events"}, None)
    old = json.loads(site["predictions/latest.json"])
    old["generated_at"] = "2026-01-01T00:00:00+00:00"
    site["predictions/latest.json"] = json.dumps(old).encode()
    web._memory["data"] = None

    def broken():
        raise RuntimeError("data source is down")
    monkeypatch.setattr(web, "live_data", broken)
    r = get("/api/forecast")
    assert r["statusCode"] == 200
    assert json.loads(r["body"])["generated_at"].startswith("2026-01-01")
    assert not json.loads(get("/api/health")["body"])["ok"]


def test_no_predictions_gives_a_clear_error(site, monkeypatch):
    monkeypatch.setattr(web, "live_data", lambda: {})
    assert get("/api/forecast")["statusCode"] == 503
