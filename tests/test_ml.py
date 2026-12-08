"""Tests af ML-prototypen (del 3)."""

from app.ml_model import MAX_OFFSET, generate_synthetic_data, model


def test_synthetic_data_shape():
    X, y = generate_synthetic_data(n=50)
    assert X.shape == (50, 5)
    assert y.shape == (50,)


def test_recommendation_stays_near_target():
    rec, conf = model.recommend(25.0, 20.0, [22, 24], hour=14, target=22.0)
    assert abs(rec - 22.0) <= MAX_OFFSET
    assert 0.0 <= conf <= 1.0


def test_night_is_cooler_than_day():
    night, _ = model.recommend(22.0, 10.0, [10], hour=2, target=22.0)
    day, _ = model.recommend(22.0, 10.0, [10], hour=13, target=22.0)
    assert night < day


def test_missing_forecast_lowers_confidence():
    _, with_fc = model.recommend(22.0, 10.0, [10, 10], hour=12, target=22.0)
    _, without = model.recommend(22.0, 10.0, None, hour=12, target=22.0)
    assert without < with_fc
