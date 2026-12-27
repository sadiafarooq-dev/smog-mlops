"""AWS Lambda: serves the website and the API.

    /                 the website
    /api/forecast     predictions for all cities (JSON)
    /api/monitoring   old forecasts compared with what really happened
    /api/lab          timeline of the parallel training, the speed tests, the crash test
    /api/evidence     how good the forecasts are against real sensors
    /api/alert        the text of a smog alert for one city
    /api/push/...     turn the alerts of a phone on or off
    /telegram         answers people who write to the Telegram bot (only if one is connected)
    /api/health       is everything working?
Every hour AWS also calls this function to refresh and save everything.
"""
import base64
import io
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import joblib

from smog import monitor, push, realserve, telegram
from smog.config import CITIES
from smog.predict import VERSION, live_data, predict_all

BUCKET = os.environ.get("BUCKET", "")
LATEST = "predictions/latest.json"
RECORDS = "predictions/monitoring/records.json"
REPORT = "predictions/monitoring/report.json"
MAX_AGE = 75 * 60      # seconds before predictions count as old
RETRY_WAIT = 5 * 60    # wait this long before trying again
HERE = Path(__file__).parent
FILES = {"/": ("index.html", "text/html"), "/style.css": ("style.css", "text/css"),
         "/app.js": ("app.js", "text/javascript"), "/text.js": ("text.js", "text/javascript"),
         "/sw.js": ("sw.js", "text/javascript"), "/manifest.json": ("manifest.json", "application/manifest+json")}
PAGES = {path: ((HERE / name).read_text(encoding="utf-8"), kind)
         for path, (name, kind) in FILES.items()}
ICONS = {f"/icon-{n}.png": base64.b64encode((HERE / f"icon-{n}.png").read_bytes()).decode()
         for n in (192, 512)}
APP = base64.b64encode((HERE / "clearsky.apk").read_bytes()).decode()  # the Android app
URDU = telegram.urdu_names(PAGES["/text.js"][0])
_memory = {"data": None, "tried_at": 0.0, "lab": None, "lab_at": 0.0,
           "real": (None, None), "push": None}
_s3 = None


def s3():
    global _s3
    if _s3 is None:
        import boto3
        _s3 = boto3.client("s3")
    return _s3


def read(key):
    return s3().get_object(Bucket=BUCKET, Key=key)["Body"].read()


def write(key, value):
    s3().put_object(Bucket=BUCKET, Key=key, Body=json.dumps(value).encode(),
                    ContentType="application/json")


def load_model(city):
    # These files come only from our own private bucket.
    try:
        calibration = json.loads(read(f"models/{city}.calibration.json"))
    except Exception as e:  # not there until the first training after an update
        print("no calibration for", city, type(e).__name__)
        calibration = None
    return (joblib.load(io.BytesIO(read(f"models/{city}.joblib"))),
            json.loads(read(f"models/{city}.json")), calibration)


def age(data):
    made = datetime.fromisoformat(data["generated_at"])
    return (datetime.now(timezone.utc) - made).total_seconds()


def history_key(hour):
    return f"predictions/history/{hour}.json"


def check_old_forecasts(data):
    try:
        records = json.loads(read(RECORDS))
    except Exception:
        records = {}
    records = monitor.update(records, data, lambda hour: json.loads(read(history_key(hour))))
    write(RECORDS, records)
    write(REPORT, monitor.report(records, data))


def load_real(version):
    if _memory["real"][0] != version:
        _memory["real"] = version, joblib.load(io.BytesIO(read(f"models/real/{version}.joblib")))
    return _memory["real"][1]


def add_real_sensors(data, weather):
    """What will the real sensors on the ground show? The site still works without them."""
    try:
        real = realserve.refresh(weather, read, write, load_real)
    except Exception as e:
        print("no real sensors this time:", type(e).__name__, e)
        real = {"cities": {}, "info": None}
    data["real"] = real["info"]
    try:
        data["telegram"] = json.loads(read("models/telegram.json"))
    except Exception:  # Telegram is not connected yet
        data["telegram"] = None
    for c in data["cities"]:
        c["real"] = real["cities"].get(c["id"])


def refresh():
    _memory["tried_at"] = time.time()
    weather = live_data()
    data = predict_all(weather, load_model)
    add_real_sensors(data, weather)
    write(LATEST, data)
    write(history_key(monitor.key(datetime.now(timezone.utc))),
          {"generated_at": data["generated_at"],
           "cities": [{k: c[k] for k in ("id", "now", "forecast")} for c in data["cities"]]})
    _memory["data"] = data
    try:
        check_old_forecasts(data)
    except Exception as e:  # monitoring must never stop the forecasts
        print("monitoring failed:", type(e).__name__, e)
    return data


def current(data):
    if not data or data.get("version") != VERSION or age(data) >= MAX_AGE:
        return False
    # Some cities missing? Try again soon, their models may have just arrived.
    return not data["problems"] or age(data) < RETRY_WAIT


def get_predictions():
    """Memory first, then S3, then a new prediction. Old data beats no data."""
    data = _memory["data"]
    if current(data):
        return data
    try:
        saved = json.loads(read(LATEST))
        if not data or age(saved) < age(data):
            data = _memory["data"] = saved
    except Exception as e:
        print("no saved predictions:", type(e).__name__)
    if current(data):
        return data
    if time.time() - _memory["tried_at"] > RETRY_WAIT:
        try:
            return refresh()
        except Exception as e:
            print("refresh failed:", type(e).__name__, e)
    if data:
        return data
    raise RuntimeError("no predictions available")


def get_lab():
    if _memory["lab"] and time.time() - _memory["lab_at"] < 600:
        return _memory["lab"]

    def load(name):
        try:
            return json.loads(read(f"models/{name}"))
        except Exception:
            return None
    with ThreadPoolExecutor(3) as pool:
        timeline, tests, crash = pool.map(load, ["lab.json", "speedtests.json", "cluster.json"])
    # Until the speed tests run again, show the results measured on 25 December 2026.
    tests = tests or json.loads((HERE / "speedtests.json").read_text())
    _memory.update(lab={"timeline": timeline, "speedtests": tests, "crash": crash}, lab_at=time.time())
    return _memory["lab"]


def get_evidence():
    try:
        out = json.loads(read("models/evidence.json"))
    except Exception:  # until the test runs on GitHub: the results of 25 December 2026
        out = json.loads((HERE / "evidence.json").read_text())
    try:
        out["wind"] = json.loads(read("models/wind.json"))
    except Exception:
        out["wind"] = None
    return json.dumps(out)


def pusher():
    if _memory.get("push") is None:
        _memory["push"] = push.Push(s3(), BUCKET)
    return _memory["push"]


def sent_values(event):
    """The JSON that came with a request."""
    body = event.get("body") or "{}"
    if event.get("isBase64Encoded"):
        body = base64.b64decode(body)
    values = json.loads(body)
    return values if isinstance(values, dict) else {}


def push_reply(path, event):
    if path == "/api/push/key":
        return reply(200, json.dumps({"key": pusher().public_key()}), cache=0)
    if event.get("requestContext", {}).get("http", {}).get("method", "POST") != "POST":
        return reply(405, json.dumps({"error": "Use POST"}), cache=0)
    try:
        v = sent_values(event)
        endpoint = str(v.get("endpoint", ""))
        if path == "/api/push/on":
            ok = pusher().subscribe(endpoint, str(v.get("city")), str(v.get("lang")))
            return reply(200 if ok else 400, json.dumps({"ok": ok}), cache=0)
        if path == "/api/push/off":
            pusher().stop(endpoint)
            return reply(200, json.dumps({"ok": True}), cache=0)
    except ValueError:
        return reply(400, json.dumps({"ok": False}), cache=0)
    return reply(404, json.dumps({"error": "Page not found"}))


def telegram_reply(event):
    """Telegram sends a message, and our answer goes back in the same request."""
    try:
        answer = telegram.answer(sent_values(event), get_predictions(), URDU)
    except Exception as e:  # always say "received", or Telegram repeats the message for hours
        print("telegram:", type(e).__name__, e)
        answer = None
    return reply(200, json.dumps(answer or {}), cache=0)


def reply(status, body, kind="application/json", cache=60):
    return {"statusCode": status, "body": body,
            "headers": {"content-type": f"{kind}; charset=utf-8",
                        "cache-control": f"public, max-age={cache}",
                        "x-content-type-options": "nosniff"}}


def health(data):
    ok = age(data) < 3 * 3600 and not data["problems"]
    return {"ok": ok, "cities": len(data["cities"]), "age_minutes": round(age(data) / 60),
            "problems": data["problems"]}


def handler(event, context):
    if event.get("source") == "aws.events":  # the hourly refresh
        data = refresh()
        try:
            pusher().evening(data)
        except Exception as e:  # alerts must never stop the forecasts
            print("alerts failed:", type(e).__name__, e)
        return {"cities": len(data["cities"]), "problems": data["problems"]}
    path = event.get("rawPath", "/").rstrip("/") or "/"
    if path == "/telegram":
        return telegram_reply(event)
    if path in PAGES:
        return reply(200, *PAGES[path])
    if path == "/clearsky.apk":
        return {"statusCode": 200, "body": APP, "isBase64Encoded": True,
                "headers": {"content-type": "application/vnd.android.package-archive",
                            "content-disposition": 'attachment; filename="ClearSky-Pakistan.apk"',
                            "cache-control": "public, max-age=300"}}
    if path in ICONS:
        return {"statusCode": 200, "body": ICONS[path], "isBase64Encoded": True,
                "headers": {"content-type": "image/png", "cache-control": "public, max-age=86400"}}
    try:
        if path.startswith("/api/push/"):
            return push_reply(path, event)
        if path == "/api/alert":
            q = event.get("queryStringParameters") or {}
            if q.get("city") not in CITIES or q.get("lang") not in ("en", "ur"):
                return reply(400, json.dumps({"error": "Unknown city or language"}), cache=0)
            return reply(200, json.dumps(push.message(get_predictions(), q["city"], q["lang"], URDU)), cache=0)
        if path == "/api/forecast":
            return reply(200, json.dumps(get_predictions()))
        if path == "/api/health":
            return reply(200, json.dumps(health(get_predictions())), cache=0)
        if path == "/api/monitoring":
            return reply(200, read(REPORT).decode())
        if path == "/api/lab":
            return reply(200, json.dumps(get_lab()))
        if path == "/api/evidence":
            return reply(200, get_evidence())
    except Exception as e:
        print("error:", path, type(e).__name__, e)
        return reply(503, json.dumps({"error": "Not ready yet. Try again in a few minutes."}), cache=0)
    return reply(404, json.dumps({"error": "Page not found"}))
