"""Project settings: which cities we forecast and what we predict."""

CITIES = {
    "lahore": (31.5497, 74.3436),
    "karachi": (24.8607, 67.0011),
    "islamabad": (33.6844, 73.0479),
    "faisalabad": (31.4504, 73.1350),
    "multan": (30.1575, 71.5249),
    "peshawar": (34.0151, 71.5249),
    "quetta": (30.1798, 66.9750),
    "sialkot": (32.4945, 74.5229),
    "gujranwala": (32.1877, 74.1945),
    "hyderabad": (25.3960, 68.3578),
    "sargodha": (32.0836, 72.6711),
    "bahawalpur": (29.3956, 71.6836),
    "sukkur": (27.7052, 68.8574),
    "larkana": (27.5590, 68.2120),
    "rahim_yar_khan": (28.4202, 70.2952),
    "dera_ghazi_khan": (30.0561, 70.6348),
    "dera_ismail_khan": (31.8313, 70.9017),
    "abbottabad": (34.1688, 73.2215),
    "mardan": (34.1986, 72.0404),
    "gujrat": (32.5742, 74.0754),
    "jhang": (31.2681, 72.3181),
    "sahiwal": (30.6682, 73.1114),
    "okara": (30.8138, 73.4534),
    "nawabshah": (26.2442, 68.4100),
    "mirpur_khas": (25.5276, 69.0111),
    "gwadar": (25.1264, 62.3225),
    "turbat": (26.0031, 63.0544),
    "khuzdar": (27.8000, 66.6167),
    "mingora": (34.7717, 72.3600),
    "bannu": (32.9861, 70.6042),
}


def city_name(city):
    return city.replace("_", " ").title()


SITE_URL = "https://g7g3zzradi4fj3hotia74jwv3a0pxrlq.lambda-url.ap-southeast-2.on.aws/"

TARGET = "us_aqi"      # what we predict
HORIZON = 24           # how many hours ahead
HISTORY_DAYS = 3 * 365 # how much past data to train on
DELAY_DAYS = 7         # the weather archive is published a few days late

AQI_MAX = 500           # the official US AQI scale ends here

AIR_VARS = ["us_aqi", "pm2_5", "pm10", "nitrogen_dioxide", "ozone"]
WEATHER_VARS = ["temperature_2m", "relative_humidity_2m",
                "wind_speed_10m", "surface_pressure", "precipitation"]

# A new model must be at least this much better before it replaces the old one.
MIN_IMPROVEMENT = 0.005   # 0.5%
