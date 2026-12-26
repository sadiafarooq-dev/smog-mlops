import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "app"))
import handler as web  # noqa: E402

from smog import telegram, wind  # noqa: E402
from smog.config import CITIES  # noqa: E402


def test_directions():
    assert 60 < wind.BEARING["karachi"]["mirpur_khas"] < 90      # east, a little north
    assert wind.BEARING["lahore"]["gujranwala"] > 340 or wind.BEARING["lahore"]["gujranwala"] < 20   # north
    # Wind FROM the north brings Gujranwala's air to Lahore. Wind from the south does not.
    t = pd.date_range("2026-01-01", periods=48, freq="h")
    speed = pd.Series(10.0, index=t)
    for degrees, brings in ((0, True), (180, False)):
        w = wind.average_wind(speed, pd.Series(float(degrees), index=t))
        assert (wind.upwind_weight(w, "lahore", "gujranwala", 70).iloc[-1] > 0.1) == brings


def test_average_of_350_and_10_degrees_is_north():
    t = pd.date_range("2026-01-01", periods=24, freq="h")
    w = wind.average_wind(pd.Series(10.0, index=t), pd.Series([350.0, 10.0] * 12, index=t)).iloc[-1]
    assert abs(w["u"]) < 0.01 and w["v"] > 9


def test_wind_download_continues_after_a_stop(monkeypatch):
    from smog import data
    store, asked = {}, []

    def fake(url, city, names, start, end, tries):
        asked.append(city)
        if len(asked) > 7:
            raise RuntimeError("Daily API request limit exceeded")
        t = pd.date_range(start, pd.Timestamp(end) + pd.Timedelta(hours=23), freq="h", name="time")
        return pd.DataFrame({names[0]: 90.0}, index=t)
    monkeypatch.setattr(data, "_get_hourly", fake)
    monkeypatch.setattr(wind.time, "sleep", lambda s: None)
    first = wind.update(store.get, store.__setitem__)
    done = {c.split("|")[0] for c in first}
    assert len(done) == 3 and len(asked) < 12        # it stopped quickly and kept three cities
    asked.clear()

    def good(url, city, names, start, end, tries):
        asked.append(city)
        t = pd.date_range(start, pd.Timestamp(end) + pd.Timedelta(hours=23), freq="h", name="time")
        return pd.DataFrame({names[0]: 90.0}, index=t)
    monkeypatch.setattr(data, "_get_hourly", good)
    table = wind.update(store.get, store.__setitem__)
    assert not done & set(asked) and {c.split("|")[0] for c in table} == set(CITIES)


@pytest.fixture
def forecast():
    def city(i, c):
        real = {"source": "own", "aqi": 40 + 12 * i, "pm": 5 * i, "low": 3 * i, "high": 7 * i, "nearest": "multan", "km": 9}
        if c == "gwadar":
            real = {"source": "none"}
        return {"id": c, "tomorrow": {"aqi": 77}, "real": real}
    return {"generated_at": datetime.now(timezone.utc).isoformat(),
            "cities": [city(i, c) for i, c in enumerate(CITIES)]}


def test_alert_only_when_needed(forecast):
    text = telegram.alert_text(forecast, web.URDU)
    assert "Bannu" in text and "Lahore" not in text and len(text) < 4096
    assert text.index("Bannu") < text.index("Mingora")          # the worst city is first
    for c in forecast["cities"]:
        c["real"] = {**c["real"], "aqi": 90}
    assert telegram.alert_text(forecast, web.URDU) is None


@pytest.mark.parametrize("text,city", [
    ("Lahore", "lahore"), ("  lahore air? ", "lahore"), ("لاہور", "lahore"), ("dera ghazi khan", "dera_ghazi_khan"),
    ("DG Khan", "dera_ghazi_khan"), ("/lahore", None), ("/start", None), ("Paris", None), ("fais", "faisalabad"),
    ("dera", None), ("", None), ("air in Rahim Yar Khan tomorrow", "rahim_yar_khan")])
def test_city_names(text, city):
    assert telegram.find_city(text, web.URDU) == city


def test_bot_answers_over_the_website(forecast, monkeypatch):
    monkeypatch.setattr(web, "get_predictions", lambda: forecast)

    def say(text, kind="private"):
        body = json.dumps({"message": {"text": text, "chat": {"id": 5, "type": kind}}})
        return json.loads(web.handler({"rawPath": "/telegram", "body": body}, None)["body"])
    r = say("لاہور")
    assert r["method"] == "sendMessage" and r["chat_id"] == 5 and "Lahore" in r["text"]
    assert "Satellite" in say("gwadar")["text"]
    assert "&lt;b&gt;" in say("<b>x")["text"]                   # people can not inject HTML
    assert "city name" in say("/start")["text"]
    assert say("Lahore", "channel") == {}
    assert web.handler({"rawPath": "/telegram", "body": "not json"}, None)["statusCode"] == 200


def test_password_is_never_printed(monkeypatch):
    import requests

    def broken(url, **_):
        raise requests.ConnectionError(url)
    monkeypatch.setattr(telegram.requests, "post", broken)
    with pytest.raises(SystemExit) as e:
        telegram.call("SECRET123", "getMe")
    assert "SECRET123" not in str(e.value)


def test_not_set_up_is_not_an_error(monkeypatch, capsys):
    monkeypatch.delenv("TELEGRAM_TOKEN", raising=False)
    telegram.main()
    assert "not set up yet" in capsys.readouterr().out
