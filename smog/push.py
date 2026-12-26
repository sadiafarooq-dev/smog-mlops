"""Smog alerts from our own website to the phone. No app, no account, no phone number.

The browser gives us a "push address". When we knock on it, the phone wakes up, asks our
website for the newest forecast of its city and shows it. We store only the push address,
the city and the language. Nobody else can knock: every message is signed with our key.
"""
import base64
import hashlib
import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

import requests
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, utils

from smog.config import CITIES, SITE_URL, city_name
from smog.telegram import ADVICE, ALERT, LEVELS, forecast_of, level

FOLDER = "predictions/push/"
MOST = 2000                      # a limit, so that nobody can fill our storage
EVENING = range(19, 22)          # Pakistan time. Normally the first hourly run after 7 PM
PAKISTAN = timezone(timedelta(hours=5))
# Our server only ever knocks on the push services of the browsers, never on another address.
SERVICES = (".push.services.mozilla.com", ".notify.windows.com", ".push.apple.com")


def b64(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def allowed(endpoint):
    try:
        u = urlsplit(endpoint)
        host, port = u.hostname or "", u.port
    except (ValueError, AttributeError, TypeError):
        return False
    return (u.scheme == "https" and port in (None, 443) and not u.username and len(endpoint) < 1000
            and (host == "fcm.googleapis.com" or host.endswith(SERVICES)))


class Push:
    """`s3` is the Amazon client. Everything is saved in the private bucket."""

    def __init__(self, s3, bucket, post=requests.post):
        self.s3, self.bucket, self.post, self._key = s3, bucket, post, None

    def _read(self, name):
        return self.s3.get_object(Bucket=self.bucket, Key=FOLDER + name)["Body"].read()

    def _write(self, name, body, **condition):
        self.s3.put_object(Bucket=self.bucket, Key=FOLDER + name, Body=body, **condition)

    # ---- our signature
    def key(self):
        """Made once, the first time it is needed. If two copies of the website try it at the
        same moment, "write only if it does not exist" lets one win, and both use that one."""
        if self._key is None:
            new = ec.generate_private_key(ec.SECP256R1()).private_bytes(
                serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
            try:
                pem = self._read("key.pem")
            except self.s3.exceptions.NoSuchKey:
                try:
                    self._write("key.pem", new, IfNoneMatch="*")
                except self.s3.exceptions.ClientError as e:
                    if e.response["ResponseMetadata"]["HTTPStatusCode"] not in (409, 412):
                        raise
                pem = self._read("key.pem")
            self._key = serialization.load_pem_private_key(pem, None)
        return self._key

    def public_key(self):
        return b64(self.key().public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint))

    def signature(self, endpoint):
        u = urlsplit(endpoint)
        text = ".".join(b64(json.dumps(x).encode()) for x in (
            {"typ": "JWT", "alg": "ES256"},
            {"aud": f"{u.scheme}://{u.netloc}", "exp": int(time.time()) + 6 * 3600, "sub": SITE_URL}))
        r, s = utils.decode_dss_signature(self.key().sign(text.encode(), ec.ECDSA(hashes.SHA256())))
        return f"vapid t={text}.{b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}, k={self.public_key()}"

    # ---- who wants alerts
    def _name(self, endpoint):
        return f"people/{hashlib.sha256(endpoint.encode()).hexdigest()}.json"

    def _names(self):
        out, token = [], {}
        while True:
            r = self.s3.list_objects_v2(Bucket=self.bucket, Prefix=FOLDER + "people/", **token)
            out += [o["Key"][len(FOLDER):] for o in r.get("Contents", [])]
            if not r.get("IsTruncated"):
                return out
            token = {"ContinuationToken": r["NextContinuationToken"]}

    def subscribe(self, endpoint, city, lang):
        """Save the wish and send a first message, so people see at once that it works."""
        if not allowed(endpoint) or city not in CITIES or lang not in ("en", "ur"):
            return False
        name = self._name(endpoint)
        names = self._names()
        if name not in names and len(names) >= MOST:
            return False
        self._write(name, json.dumps({"endpoint": endpoint, "city": city, "lang": lang}).encode())
        return self.knock(endpoint)

    def stop(self, endpoint):
        """The address is really removed. Only an empty note with an unreadable name stays."""
        name = self._name(endpoint)
        if name in self._names():
            self._write(name, b"{}")

    # ---- sending
    def knock(self, endpoint):
        try:
            r = self.post(endpoint, headers={"Authorization": self.signature(endpoint), "TTL": "14400",
                                             "Urgency": "high", "Content-Length": "0"},
                          timeout=10, allow_redirects=False)
        except requests.RequestException as e:
            print("push failed:", type(e).__name__)
            return False
        if r.status_code in (404, 410):      # the person removed the permission in the browser
            self.stop(endpoint)
        elif r.status_code >= 300:
            print("push service said", r.status_code)
        return r.status_code < 300

    def evening(self, data, now=None):
        """Once a day: knock on every phone whose city expects unhealthy air."""
        now = (now or datetime.now(timezone.utc)).astimezone(PAKISTAN)
        if now.hour not in EVENING:
            return None
        # Marked as done BEFORE sending. If something breaks, people get no message, never two.
        try:
            self._write(f"sent/{now:%Y-%m-%d}.json", b"{}", IfNoneMatch="*")
        except self.s3.exceptions.ClientError as e:
            if e.response["ResponseMetadata"]["HTTPStatusCode"] in (409, 412):
                return None
            raise
        bad = {c["id"] for c in data["cities"] if forecast_of(c)[0] > ALERT}
        with ThreadPoolExecutor(16) as pool:
            people = list(pool.map(lambda n: json.loads(self._read(n)), self._names()))
            wake = [p["endpoint"] for p in people if p.get("city") in bad]
            sent = sum(pool.map(self.knock, wake))
        out = {"cities": len(bad), "people": len(wake), "sent": sent}
        print("evening alerts:", out)
        return out


def message(data, city, lang, urdu):
    """What the phone shows."""
    c = next(c for c in data["cities"] if c["id"] == city)
    aqi, pm = forecast_of(c)
    n = level(aqi)
    number = aqi if aqi < 500 else "500+"
    if lang == "ur":
        title = f"{urdu[city]}: {number}، {LEVELS[n][3]}"
        body = f"اگلے 24 گھنٹوں کی اوسط۔ {ADVICE['ur'][n]}"
    else:
        title = f"{city_name(city)}: {number}, {LEVELS[n][2].lower()}"
        body = f"Average for the next 24 hours. {ADVICE['en'][n]}"
    return {"title": title, "body": body + (f" {pm}" if pm else ""), "lang": lang, "url": f"/#{city}"}
