import base64
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import boto3
import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, utils

sys.path.insert(0, str(Path(__file__).parents[1] / "app"))
import handler as web  # noqa: E402

from smog import push  # noqa: E402

moto = pytest.importorskip("moto")
PHONE = "https://fcm.googleapis.com/fcm/send/abc"
EVENING = datetime(2026, 12, 26, 14, 20, tzinfo=timezone.utc)      # 7:20 PM in Pakistan


class Service:
    """Plays the part of Google's push service."""
    def __init__(self):
        self.calls, self.status = [], 201

    def __call__(self, url, headers, timeout, allow_redirects):
        assert allow_redirects is False
        self.calls.append((url, headers))
        return type("R", (), {"status_code": self.status})


@pytest.fixture
def p(monkeypatch):
    for k in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY"):
        monkeypatch.setenv(k, "x")
    monkeypatch.delenv("AWS_ENDPOINT_URL", raising=False)
    with moto.mock_aws():
        s3 = boto3.client("s3", region_name="us-east-1")
        s3.create_bucket(Bucket="test-bucket")
        yield push.Push(s3, "test-bucket", Service())


def forecast(lahore=207, karachi=90):
    def c(i, aqi):
        return {"id": i, "tomorrow": {"aqi": 1}, "real": {"source": "own", "aqi": aqi, "pm": 9, "low": 5, "high": 12}}
    return {"cities": [c("lahore", lahore), c("karachi", karachi)]}


def raw(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def test_message_is_signed_correctly(p):
    assert p.subscribe(PHONE, "lahore", "ur")
    header = p.post.calls[0][1]["Authorization"]
    token, key = header.removeprefix("vapid t=").split(", k=")
    a, b, sign = token.split(".")
    public = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), raw(key))
    s = raw(sign)
    public.verify(utils.encode_dss_signature(int.from_bytes(s[:32], "big"), int.from_bytes(s[32:], "big")),
                  f"{a}.{b}".encode(), ec.ECDSA(hashes.SHA256()))      # raises when it is wrong
    assert json.loads(raw(b))["aud"] == "https://fcm.googleapis.com"
    other = push.Push(p.s3, "test-bucket")
    assert other.public_key() == key == p.public_key()                 # the key is made only once


@pytest.mark.parametrize("url", ["http://fcm.googleapis.com/x", "https://evil.com/x", "https://169.254.169.254/",
                                 "https://fcm.googleapis.com.evil.com/x", "https://fcm.googleapis.com:8080/x",
                                 "https://a@fcm.googleapis.com/x", "https://notify.windows.com.evil.com/", "", "x"])
def test_we_never_knock_on_other_addresses(p, url):
    assert not p.subscribe(url, "lahore", "en") and not p.post.calls


def test_evening_alert_once_and_only_for_bad_air(p):
    p.subscribe(PHONE, "lahore", "en")
    p.subscribe(PHONE + "2", "karachi", "en")
    p.post.calls.clear()
    assert p.evening(forecast(), EVENING.replace(hour=8)) is None       # 1 PM: too early
    assert p.evening(forecast(), EVENING) == {"cities": 1, "people": 1, "sent": 1}
    assert [c[0] for c in p.post.calls] == [PHONE]
    assert p.evening(forecast(), EVENING.replace(hour=15)) is None      # already sent today
    assert p.evening(forecast(), EVENING.replace(day=27))["sent"] == 1  # the next day


def test_people_can_leave(p):
    p.subscribe(PHONE, "lahore", "en")
    p.stop(PHONE)
    assert p.evening(forecast(), EVENING)["people"] == 0
    assert all(b"fcm" not in p._read(n) for n in p._names())            # the address is really gone
    p.subscribe(PHONE, "lahore", "en")
    p.post.status = 410                                                 # permission removed in the browser
    p.evening(forecast(), EVENING.replace(day=27))
    p.post.status = 201
    assert p.evening(forecast(), EVENING.replace(day=28))["people"] == 0


def test_there_is_a_limit(p, monkeypatch):
    monkeypatch.setattr(push, "MOST", 1)
    assert p.subscribe(PHONE, "lahore", "en") and not p.subscribe(PHONE + "2", "lahore", "en")
    assert p.subscribe(PHONE, "karachi", "en")                          # changing the city still works


def test_the_website_side(p, monkeypatch):
    monkeypatch.setattr(web, "pusher", lambda: p)
    monkeypatch.setattr(web, "get_predictions", forecast)

    def call(path, body=None, method="POST", **q):
        e = {"rawPath": path, "queryStringParameters": q, "requestContext": {"http": {"method": method}}}
        return web.handler({**e, "body": json.dumps(body)}, None)
    assert len(raw(json.loads(call("/api/push/key", method="GET")["body"])["key"])) == 65
    good = {"endpoint": PHONE, "city": "lahore", "lang": "en"}
    assert call("/api/push/on", good)["statusCode"] == 200
    assert call("/api/push/on", good, "GET")["statusCode"] == 405
    assert call("/api/push/on", {**good, "city": "paris"})["statusCode"] == 400
    assert call("/api/push/on", ["x"])["statusCode"] == 400
    m = json.loads(call("/api/alert", city="lahore", lang="en")["body"])
    assert m["title"] == "Lahore: 207, very unhealthy" and "PM2.5 9 (5–12)" in m["body"]
    assert "لاہور" in json.loads(call("/api/alert", city="lahore", lang="ur")["body"])["title"]
    assert call("/api/alert", city="../x", lang="en")["statusCode"] == 400
    icon = web.handler({"rawPath": "/icon-192.png"}, None)
    assert base64.b64decode(icon["body"]).startswith(b"\x89PNG")
