import joblib
import pandas as pd
import pytest

from smog.config import HORIZON, TARGET
from smog.data import fake_data, make_dataset, make_features
from smog.train import decide, split_by_time, train_city


def test_target_is_exactly_24_hours_ahead():
    df = fake_data(30)
    X, y = make_dataset(df)
    t = X.index[10]
    assert y.loc[t] == df[TARGET].loc[t + pd.Timedelta(hours=HORIZON)]


def test_features_do_not_see_the_future():
    df = fake_data(30)
    t = df.index[400]
    changed = df.copy()
    real = [c for c in df if not c.startswith("fc_")]  # forecasts are known in advance
    changed.loc[changed.index > t, real] = 9999
    pd.testing.assert_series_equal(make_features(df).loc[t], make_features(changed).loc[t])


def test_split_answers_do_not_overlap():
    X, y = make_dataset(fake_data(60))
    train, val, test = split_by_time(X, y)
    gap = pd.Timedelta(hours=HORIZON)
    assert train[0].index[-1] + gap < val[0].index[0]
    assert val[0].index[-1] + gap < test[0].index[0]


def test_training_saves_a_model_that_can_predict(tmp_path):
    df = fake_data(60)
    report = train_city("lahore", df, workers=2, out=tmp_path)
    saved = joblib.load(tmp_path / "lahore" / "model.joblib")
    X, _ = make_dataset(df)
    assert len(saved["model"].predict(X[saved["features"]].tail(3))) == 3
    assert report["test"]["rmse"] > 0


def test_forecast_used_is_for_24_hours_ahead():
    df = fake_data(30)
    t = df.index[400]
    row = make_features(df).loc[t]
    assert row["tomorrow_wind_speed_10m"] == df["fc_wind_speed_10m"].loc[t + pd.Timedelta(hours=HORIZON)]


def test_quality_gate():
    assert decide(new=20, baseline=25, champion=None)[0]        # first good model
    assert not decide(new=26, baseline=25, champion=None)[0]    # worse than guessing
    assert decide(new=20, baseline=25, champion=22)[0]          # clearly better
    assert not decide(new=21.99, baseline=25, champion=22)[0]   # too small to matter
    assert not decide(new=23, baseline=25, champion=22)[0]      # worse


def test_old_model_is_kept_when_new_one_is_not_better(tmp_path):
    df = fake_data(60)
    first = train_city("lahore", df, workers=2, out=tmp_path / "a")
    assert first["champion_test"] is None
    second = train_city("lahore", df, workers=2, out=tmp_path / "b",
                        champion=tmp_path / "a" / "lahore" / "model.joblib")
    assert second["champion_test"] == second["test"]
    assert not second["promoted"]


def test_only_new_days_are_downloaded(monkeypatch):
    from datetime import datetime, timedelta, timezone
    from smog import config, data
    end = datetime.now(timezone.utc).date() - timedelta(days=config.DELAY_DAYS)
    full = fake_data(1100)
    full.index = pd.date_range(end=pd.Timestamp(end) + pd.Timedelta(hours=23), periods=len(full), freq="h", name="time")
    full.loc[full.index[-5], TARGET] = 700
    asked = []

    def fake_download(city, start, stop):
        asked.append((stop - start).days)
        return full.loc[str(start):].copy()
    monkeypatch.setattr(data, "_download", fake_download)
    monkeypatch.setattr(data, "saved_data", lambda c: None)
    everything = data.download("lahore")
    monkeypatch.setattr(data, "saved_data", lambda c: everything.iloc[:-48])
    update = data.download("lahore")
    assert asked[0] == config.HISTORY_DAYS and asked[1] <= 8
    pd.testing.assert_frame_equal(update, everything, check_freq=False)
    assert update[TARGET].max() == config.AQI_MAX


def test_busy_data_service_does_not_stop_training(monkeypatch):
    import requests
    from datetime import datetime, timedelta, timezone

    from smog import data
    end = pd.Timestamp(datetime.now(timezone.utc).date() - timedelta(days=data.DELAY_DAYS))
    old = data.fake_data(500)

    def busy(*_):
        raise requests.HTTPError("429 Too Many Requests")
    monkeypatch.setattr(data, "_download", busy)
    monkeypatch.setattr(data, "saved_data", lambda c: old)
    for days_behind in (0, 3):     # 0: nothing new to ask for. 3: the service says no.
        old.index = pd.date_range(end=end + pd.Timedelta(hours=23) - pd.Timedelta(days=days_behind),
                                  periods=len(old), freq="h", name="time")
        assert len(data.download("lahore")) == len(old)
    old.index = old.index - pd.Timedelta(days=30)
    with pytest.raises(requests.HTTPError):
        data.download("lahore")    # too old to be used
