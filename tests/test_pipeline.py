import joblib
import pandas as pd

from smog.config import HORIZON, TARGET
from smog.data import fake_data, make_dataset, make_features
from smog.train import split_by_time, train_city


def test_target_is_exactly_24_hours_ahead():
    df = fake_data(30)
    X, y = make_dataset(df)
    t = X.index[10]
    assert y.loc[t] == df[TARGET].loc[t + pd.Timedelta(hours=HORIZON)]


def test_features_do_not_see_the_future():
    df = fake_data(30)
    t = df.index[400]
    changed = df.copy()
    changed.loc[changed.index > t] = 9999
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
