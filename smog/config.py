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
}

TARGET = "us_aqi"      # what we predict
HORIZON = 24           # how many hours ahead
HISTORY_DAYS = 3 * 365 # how much past data to train on
DELAY_DAYS = 7         # the weather archive is published a few days late

AIR_VARS = ["us_aqi", "pm2_5", "pm10", "nitrogen_dioxide", "ozone"]
WEATHER_VARS = ["temperature_2m", "relative_humidity_2m",
                "wind_speed_10m", "surface_pressure", "precipitation"]

# A new model must be at least this much better before it replaces the old one.
MIN_IMPROVEMENT = 0.005   # 0.5%
