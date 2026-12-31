import pandas as pd
import pytest

from dawnline.features.build import OPERATOR_FORECAST, SEASONAL_NAIVE, TARGET
from dawnline.training.evaluate import BASELINES, baseline_scores, score_forecasts


def test_scores_are_worked_out_from_each_hours_error():
    rows = pd.DataFrame({TARGET: [1_000.0, 2_000.0], "high": [1_100.0, 2_100.0]})

    score = score_forecasts(rows, {"too high": "high"}).iloc[0]

    assert score["hours"] == 2
    # Errors of 100 MW on 1,000 and on 2,000: 10% and 5%.
    assert score["mape_pct"] == pytest.approx(7.5)
    assert score["mae_mw"] == pytest.approx(100.0)
    assert score["bias_pct"] == pytest.approx(7.5)


def test_bias_shows_the_direction_that_mape_hides():
    rows = pd.DataFrame(
        {TARGET: [1_000.0, 1_000.0], "low": [900.0, 900.0], "mixed": [900.0, 1_100.0]}
    )

    scores = score_forecasts(rows, {"low": "low", "mixed": "mixed"}).set_index("forecast")

    assert scores["mape_pct"].tolist() == pytest.approx([10.0, 10.0])
    assert scores["bias_pct"].tolist() == pytest.approx([-10.0, 0.0])


def test_every_forecast_is_scored_on_the_same_hours():
    rows = pd.DataFrame(
        {
            TARGET: [1_000.0, 1_000.0, None, 1_000.0],
            "always": [1_100.0, 1_500.0, 1_000.0, 1_100.0],
            "sometimes": [1_000.0, None, 1_000.0, 1_000.0],
        }
    )

    scores = score_forecasts(rows, {"a": "always", "s": "sometimes"}).set_index("forecast")

    assert scores["hours"].tolist() == [2, 2]
    assert scores["hours_left_out"].tolist() == [2, 2]
    # The hour where "always" was 500 MW out is not counted, because "sometimes" lacks it.
    assert scores.loc["a", "mape_pct"] == pytest.approx(10.0)


def test_baselines_are_scored_for_each_validation_quarter_and_the_held_out_year():
    days = pd.date_range("2024-12-01", "2026-01-31", freq="D")
    features = pd.DataFrame(
        {"delivery_date": days, TARGET: 1_000.0, SEASONAL_NAIVE: 1_100.0, OPERATOR_FORECAST: 990.0}
    )

    scores = baseline_scores(features)

    assert scores["period"].unique().tolist() == [
        "2025 Q1",
        "2025 Q2",
        "2025 Q3",
        "2025 Q4",
        "2026 held out",
    ]
    assert set(scores["forecast"]) == set(BASELINES)
    held_out = scores[scores["period"] == "2026 held out"].set_index("forecast")
    assert held_out["hours"].tolist() == [31, 31]
    assert held_out.loc["operator", "mape_pct"] == pytest.approx(1.0)
    assert held_out.loc["same hour last week", "mape_pct"] == pytest.approx(10.0)
