"""AWS Lambda: serves the website and the prediction API.

    /               the website
    /api/forecast   predictions for all cities (JSON)
    /api/health     is everything working?
Every hour AWS also calls this function to refresh and save the predictions.
"""
import io
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

import joblib

from smog.predict import live_data, predict_all

BUCKET = os.environ.get("BUCKET", "")
LATEST = "predictions/latest.json"
MAX_AGE = 75 * 60      # seconds before predictions count as old
RETRY_WAIT = 5 * 60    # after a failure, wait before trying again
PAGE = (Path(__file__).parent / "index.html").read_text(encoding="utf-8")
_memory = {"data": None, "failed_at": 0.0}
_s3 = None


def s3():
    global _s3
    if _s3 is None:
        import boto3
        _s3 = boto3.client("s3")
    return _s3


def read(key):
    return s3().get_object(Bucket=BUCKET, Key=key)["Body"].read()


def load_model(city):
    # These files come only from our own private bucket.
    try:
        calibration = json.loads(read(f"models/{city}.calibration.json"))
    except Exception as e:  # not there until the first training after this update
        print("no calibration for", city, type(e).__name__)
        calibration = None
    return (joblib.load(io.BytesIO(read(f"models/{city}.joblib"))),
            json.loads(read(f"models/{city}.json")), calibration)


def age(data):
    made = datetime.fromisoformat(data["generated_at"])
    return (datetime.now(timezone.utc) - made).total_seconds()


def refresh():
    data = predict_all(live_data(), load_model)
    body = json.dumps(data).encode()
    hour = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H")
    for key in (LATEST, f"predictions/history/{hour}.json"):  # history: for monitoring
        s3().put_object(Bucket=BUCKET, Key=key, Body=body, ContentType="application/json")
    _memory["data"] = data
    return data


def get_predictions():
    """Memory first, then S3, then a new prediction. Old data beats no data."""
    data = _memory["data"]
    if data and age(data) < MAX_AGE:
        return data
    try:
        saved = json.loads(read(LATEST))
        if not data or age(saved) < age(data):
            data = _memory["data"] = saved
    except Exception as e:
        print("no saved predictions:", e)
    if data and age(data) < MAX_AGE:
        return data
    if time.time() - _memory["failed_at"] > RETRY_WAIT:
        try:
            return refresh()
        except Exception as e:
            _memory["failed_at"] = time.time()
            print("refresh failed:", type(e).__name__, e)
    if data:
        return data
    raise RuntimeError("no predictions available")


def reply(status, body, kind="application/json", cache=60):
    return {"statusCode": status, "body": body,
            "headers": {"content-type": f"{kind}; charset=utf-8",
                        "cache-control": f"public, max-age={cache}",
                        "x-content-type-options": "nosniff"}}


def handler(event, context):
    if event.get("source") == "aws.events":  # the hourly refresh
        data = refresh()
        return {"cities": len(data["cities"]), "problems": data["problems"]}
    path = event.get("rawPath", "/").rstrip("/") or "/"
    if path == "/":
        return reply(200, PAGE, "text/html", 300)
    if path in ("/api/forecast", "/api/health"):
        try:
            data = get_predictions()
        except Exception as e:
            print("error:", type(e).__name__, e)
            return reply(503, json.dumps({"error": "Predictions are not ready yet. Try again in a few minutes."}), cache=0)
        if path == "/api/forecast":
            return reply(200, json.dumps(data))
        ok = age(data) < 3 * 3600 and not data["problems"]
        return reply(200, json.dumps({"ok": ok, "cities": len(data["cities"]),
                                      "age_minutes": round(age(data) / 60),
                                      "problems": data["problems"]}), cache=0)
    return reply(404, json.dumps({"error": "Page not found"}))
