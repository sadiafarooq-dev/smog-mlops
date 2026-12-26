"""Smog alerts on Telegram. Free, and we store nothing about the people who use it.

    python -m smog.telegram        connect the bot, then send today's alert to the channel

The channel gets one message in the evening when smog is coming. In a private chat,
people write a city name (English or Urdu) and the website answers directly.
The password of the bot stays in GitHub. The website does not need it, because Telegram
accepts the answer inside the reply to its own request.
"""
import html
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

import requests

from smog.config import CITIES, SITE_URL, city_name

ALERT = 150          # index above 150: unhealthy for everyone
MOST = 12            # cities in one alert
OLD_HOURS = 3        # never send an old forecast
LEVELS = [(50, "🟢", "Good", "اچھی"), (100, "🟡", "Moderate", "درمیانی"),
          (150, "🟠", "Unhealthy for sensitive groups", "حساس افراد کے لیے مضر"),
          (200, "🔴", "Unhealthy", "مضر صحت"), (300, "🟣", "Very unhealthy", "انتہائی مضر صحت"),
          (9999, "🟤", "Hazardous", "خطرناک")]
ADVICE = {
    "en": ["Fine to be outside.", "Fine for most people.",
           "Children, older people and anyone with asthma or heart disease should cut down on long outdoor activity.",
           "Everyone should cut down on long outdoor activity.",
           "Avoid long outdoor activity. Children, older people and patients should stay indoors.",
           "Everyone should avoid being active outdoors."],
    "ur": ["باہر جانا ٹھیک ہے۔", "زیادہ تر لوگوں کے لیے ٹھیک ہے۔",
           "بچے، بزرگ اور دمے یا دل کے مریض دیر تک باہر نہ رہیں۔",
           "سب لوگ دیر تک باہر رہنے سے بچیں۔",
           "دیر تک باہر رہنے سے بچیں۔ بچے، بزرگ اور مریض گھر کے اندر رہیں۔",
           "سب لوگ باہر محنت یا ورزش سے بچیں۔"]}


def urdu_names(text_js):
    """The Urdu city names of the website, so that there is only one list."""
    block = re.search(r"const URDU=\{(.*?)\}", text_js, re.S).group(1)
    return dict(re.findall(r'(\w+):"([^"]+)"', block))


def level(aqi):
    return next(i for i, x in enumerate(LEVELS) if aqi <= x[0])


def forecast_of(c):
    """(index, PM2.5 text). Real sensors first, satellite-based data when there are none."""
    r = c.get("real")
    if r and r.get("source") in ("own", "hidden"):
        return r["aqi"], f"PM2.5 {r['pm']} ({r['low']}–{r['high']})"
    return c["tomorrow"]["aqi"], None


def alert_text(data, urdu):
    """The evening message, or None when no alert is needed."""
    bad = sorted(((forecast_of(c)[0], c["id"]) for c in data["cities"] if c.get("real")
                  and c["real"].get("source") in ("own", "hidden")), reverse=True)
    bad = [x for x in bad if x[0] > ALERT]
    if not bad:
        return None
    worst = level(bad[0][0])
    lines = [f"{LEVELS[level(a)][1]} <b>{city_name(c)}</b> {urdu[c]}: <b>{a if a < 500 else '500+'}</b>"
             for a, c in bad[:MOST]]
    more = len(bad) - MOST
    if more > 0:
        lines.append(f"… and {more} more cities / مزید {more} شہر")
    return "\n".join([
        "⚠️ <b>Smog alert: next 24 hours</b>", "⚠️ <b>سموگ الرٹ: اگلے 24 گھنٹے</b>", "",
        "Expected average air quality index:", *lines, "",
        ADVICE["en"][worst], ADVICE["ur"][worst], "",
        f'<a href="{SITE_URL}">See your city / اپنا شہر دیکھیں</a>',
        "<i>Student project. Follow official advice for health decisions.</i>"])


def find_city(text, urdu):
    clean = " ".join(re.sub(r"[/@].*?(?:\s|$)|[^\w\s]", " ", text.lower()).replace("_", " ").split())
    if not clean:
        return None
    names = {c.replace("_", " "): c for c in CITIES} | {u: c for c, u in urdu.items()}
    names |= {"dg khan": "dera_ghazi_khan", "di khan": "dera_ismail_khan", "ryk": "rahim_yar_khan",
              "swat": "mingora", "rawalpindi": "islamabad", "pindi": "islamabad", "راولپنڈی": "islamabad"}
    if clean in names:
        return names[clean]
    inside = [n for n in names if f" {n} " in f" {clean} "]
    if inside:
        return names[max(inside, key=len)]
    close = [c for n, c in names.items() if len(clean) >= 4 and n.startswith(clean)]
    return close[0] if len(set(close)) == 1 else None


def city_text(c, urdu):
    aqi, pm = forecast_of(c)
    n = level(aqi)
    _, dot, en, ur = LEVELS[n]
    lines = [f"{dot} <b>{city_name(c['id'])} / {urdu[c['id']]}</b>",
             f"Next 24 hours / اگلے 24 گھنٹے: <b>{aqi if aqi < 500 else '500+'}</b>", f"{en} / {ur}"]
    if pm:
        lines.append(pm)
        if c["real"]["source"] == "hidden":
            lines.append(f"Estimated from sensors in {city_name(c['real']['nearest'])}, {c['real']['km']} km away.")
    else:
        lines.append("No real sensors nearby. Satellite-based data often reads too low.")
    return "\n".join([*lines, "", ADVICE["en"][n], ADVICE["ur"][n], "",
                      f'<a href="{SITE_URL}#{c["id"]}">More / مزید</a>'])


HELP = ("Send me a city name, for example <b>Lahore</b>.\n"
        "شہر کا نام لکھیں، مثلاً <b>لاہور</b>۔\n\n30 cities: {cities}")


def answer(update, data, urdu):
    """The reply to one Telegram message, or None (for example for a photo or a channel post)."""
    message = update.get("message") or {}
    text, chat = message.get("text"), (message.get("chat") or {})
    if not text or chat.get("type") != "private":
        return None
    city = find_city(text, urdu)
    c = next((c for c in data["cities"] if c["id"] == city), None)
    if c:
        reply = city_text(c, urdu)
    else:
        reply = HELP.format(cities=", ".join(sorted(city_name(c) for c in CITIES)))
        if not text.startswith("/"):
            reply = f"I do not know “{html.escape(text[:40])}”.\n" + reply
    return {"method": "sendMessage", "chat_id": chat["id"], "text": reply, "parse_mode": "HTML",
            "link_preview_options": {"is_disabled": True}}


# ------------------------------------------------------------ runs on GitHub

def call(token, method, **values):
    """Errors never show the web address, because the bot's password is part of it."""
    try:
        r = requests.post(f"https://api.telegram.org/bot{token}/{method}", json=values, timeout=30).json()
    except requests.RequestException as e:
        raise SystemExit(f"Telegram could not be reached: {type(e).__name__}") from None
    if not r.get("ok"):
        raise SystemExit(f"Telegram said no to {method}: {r.get('description')}")
    return r["result"]


def main():
    token = os.environ.get("TELEGRAM_TOKEN", "").strip()
    channel = os.environ.get("TELEGRAM_CHANNEL", "").strip()
    if not token or not channel:
        print("Telegram is not set up yet. Add the secrets TELEGRAM_TOKEN and TELEGRAM_CHANNEL.")
        return
    channel = "@" + channel.rstrip("/").split("/")[-1].lstrip("@")
    urdu = urdu_names(Path("app/text.js").read_text(encoding="utf-8"))
    bot = call(token, "getMe")["username"]
    call(token, "setWebhook", url=f"{SITE_URL}telegram", allowed_updates=["message"])
    try:
        from smog.cluster import bucket, client
        client().put_object(Bucket=bucket(), Key="models/telegram.json", ContentType="application/json",
                            Body=json.dumps({"bot": bot, "channel": channel.lstrip("@")}).encode())
    except Exception as e:
        print("::warning::the website will not show the Telegram link yet:", type(e).__name__)
    r = requests.get(f"{SITE_URL}api/forecast", timeout=150)
    r.raise_for_status()
    data = r.json()
    hours = (datetime.now(timezone.utc) - datetime.fromisoformat(data["generated_at"])).total_seconds() / 3600
    if hours > OLD_HOURS:
        raise SystemExit(f"The forecast is {hours:.1f} hours old, so no alert was sent.")
    text = alert_text(data, urdu)
    if text is None and os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch":
        text = "✅ The smog alerts are connected. No city needs an alert today."
    if text is None:
        print("No smog alert needed today.")
        return
    call(token, "sendMessage", chat_id=channel, text=text, parse_mode="HTML",
         link_preview_options={"is_disabled": True})
    print(f"Alert sent to {channel}. The bot is @{bot}.")


if __name__ == "__main__":
    main()
