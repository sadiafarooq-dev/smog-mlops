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
    monkeypatch.setattr(web, "_memory", {"data": None, "tried_at": 0.0, "lab": None, "lab_at": 0.0})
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
    assert len(data["cities"]) == 30
    assert json.loads(get("/api/health")["body"])["ok"]
    assert get("/nothing")["statusCode"] == 404
    assert "predictions/latest.json" in site
    for path in ("/style.css", "/app.js", "/text.js"):
        assert get(path)["statusCode"] == 200
    assert get("/api/monitoring")["statusCode"] == 200
    lab = json.loads(get("/api/lab")["body"])
    assert lab["speedtests"]["machines"][-1]["machines"] == 10


def test_old_predictions_are_shown_when_the_data_source_fails(site, monkeypatch):
    web.handler({"source": "aws.events"}, None)
    old = json.loads(site["predictions/latest.json"])
    old["generated_at"] = "2026-01-01T00:00:00+00:00"
    site["predictions/latest.json"] = json.dumps(old).encode()
    web._memory.update(data=None, tried_at=0.0)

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


def test_reasons_add_up_to_the_forecast(model):
    from smog.data import make_features
    from smog.explain import explain
    bundle, _, cal = model
    b = pd.DataFrame(cal["background"]["rows"], columns=cal["background"]["columns"])
    row = make_features(fake_data(10))[bundle["features"]].iloc[[-60]]
    r = explain(bundle["model"], row, b)
    total = r["usual"] + sum(r["effects"].values())
    assert abs(total - bundle["model"].predict(row)[0]) < 1e-6


def test_monitoring_compares_the_right_hours():
    from datetime import datetime, timedelta, timezone
    from smog import monitor
    now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    iso = lambda t: t.strftime("%Y-%m-%dT%H:%M:%SZ")  # noqa: E731

    def forecast_made_at(hour):  # says 100 + lead, so we can see which lead was used
        t = datetime.strptime(hour, "%Y-%m-%dT%H").replace(tzinfo=timezone.utc)
        return {"cities": [{"id": "lahore", "now": {"aqi": 90}, "forecast": {
            "times": [iso(t + timedelta(hours=k)) for k in range(1, 25)],
            "aqi": [100 + k for k in range(1, 25)]}}]}
    data = {"generated_at": "x", "cities": [{
        "id": "lahore", "model": {"typical_error": 10}, "unusual": [],
        "past": {"times": [iso(now - timedelta(hours=k)) for k in range(47, -1, -1)],
                 "aqi": [150] * 48}}]}
    records = monitor.update({}, data, forecast_made_at)
    assert records[monitor.key(now)]["lahore"] == [150, 124, 106, 90]
    result = monitor.report(records, data)
    assert result["error_24"] == 26 and result["error_6"] == 44 and result["error_guess"] == 60
    assert result["warnings"] == ["lahore"]                       # 26 is more than 1.5 x 10
    data["cities"][0]["model"]["typical_error"] = 20
    assert monitor.report(records, data)["warnings"] == []
    empty = monitor.report(monitor.update({}, data, lambda h: 1 / 0), data)
    assert empty["checks_24"] == 0 and empty["cities"][0]["status"] == "collecting"


def test_every_city_has_an_urdu_name_and_a_place():
    text = (Path(web.__file__).parent / "text.js").read_text(encoding="utf-8")
    for city, (lat, lon) in CITIES.items():
        assert f'{city}:"' in text
        assert 23 < lat < 37.5 and 60.5 < lon < 77.5


def test_android_app_can_be_downloaded():
    import base64
    import io
    import re
    import zipfile
    r = get("/clearsky.apk")
    assert r["statusCode"] == 200 and r["headers"]["content-type"] == "application/vnd.android.package-archive"
    names = zipfile.ZipFile(io.BytesIO(base64.b64decode(r["body"]))).namelist()
    assert {"AndroidManifest.xml", "classes.dex", "resources.arsc"} <= set(names)
    root = Path(__file__).parents[1]
    used = set(re.findall(r"app/([\w.-]+)", (root / "app/Dockerfile").read_text()))
    assert "clearsky.apk" in used and all((root / "app" / f).exists() for f in used)


def test_new_name_is_on_every_page():
    for path in ("/", "/text.js", "/sw.js", "/manifest.json"):
        body = get(path)["body"]
        assert "ClearSky Pakistan" in body and "Tomorrow's air in Pakistan" not in body


def test_every_text_exists_once_in_both_languages():
    import re
    body = (Path(__file__).parents[1] / "app/text.js").read_text(encoding="utf-8")
    en, ur = body.split("const URDU")[0].split("\n},ur:{\n")
    names = [re.findall(r'(?:^|[,{\n])([A-Za-z]\w*):"', re.sub(r'"[^"]*"', '""', part)) for part in (en, ur)]
    for n in names:
        assert len(n) == len(set(n)), "used twice: " + str({x for x in n if n.count(x) > 1})
    assert set(names[0]) == set(names[1]) and len(names[0]) > 150
