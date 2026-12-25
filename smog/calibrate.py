"""Use the newest reading to improve the next few hours of a forecast.

Each hour is predicted from data 24 hours older, so the model does not know how
wrong it is right now. If it is 40 points too low now, it is probably still too
low in one hour, but that tells us little about tomorrow. So we add today's
error to the forecast and let it fade:

    corrected(h hours ahead) = model(h) + error_now * fade ** h

"fade" is chosen on the validation data and then tested on unseen data.
"""
import numpy as np

HOURS = np.arange(1, 25)


def _errors_after(residuals, fade):
    """RMSE for 1..24 hours ahead, when today's error is passed on with `fade`."""
    r = np.asarray(residuals, float)
    return np.array([np.sqrt(np.nanmean((r[h:] - fade ** h * r[:-h]) ** 2)) for h in HOURS])


def choose_fade(residuals):
    options = np.arange(0, 1, 0.01)
    return float(min(options, key=lambda f: np.mean(_errors_after(residuals, f) ** 2)))


def calibrate(val_residuals, test_residuals):
    fade = choose_fade(val_residuals)
    before, after = _errors_after(test_residuals, 0), _errors_after(test_residuals, fade)
    return {"fade": round(fade, 2),
            "error_by_hour": [round(float(e), 1) for e in after],
            "first_6_hours_before": round(float(np.sqrt(np.mean(before[:6] ** 2))), 2),
            "first_6_hours_after": round(float(np.sqrt(np.mean(after[:6] ** 2))), 2)}


def correct(values, error_now, fade):
    return np.asarray(values, float) + error_now * fade ** HOURS
