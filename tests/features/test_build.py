import numpy as np
import pandas as pd
import pytest

from dawnline.config import Region, WeatherStation
from dawnline.data import weather
from dawnline.features.build import (
    DEMAND_LAG_HOURS,
    NEWEST_DEMAND_LAG_HOURS,
    OPERATOR_FORECAST,
    SEASONAL_NAIVE,
    TARGET,
    build_features,
    calendar_features,
    delivery_date,
    feature_groups,
)

REGION = Region(
    code="TEST",
    name="Test region",
    time_zone="America/New_York",
    plausible_demand_mw=(1_000, 5_000),
    weather_stations=(WeatherStation("AAA", "Place A", 42.5, -71.25),),
)


def hourly_table(days: int = 12) -> pd.DataFrame:
    """A table shaped like data.hourly's; demand_mw is the row number, so lags are easy to read."""
    # The first hour ends at 01:00 local on 1 March 2025, so every local day is complete.
    utc_end = pd.date_range("2025-03-01 06:00", periods=days * 24, freq="h", tz="UTC").as_unit("us")
    table = pd.DataFrame(
        {
            "utc_end": utc_end,
            "local_end": utc_end.tz_convert("America/New_York").tz_localize(None),
            "demand_mw": np.arange(len(utc_end), dtype="float64"),
            "forecast_mw": 2_000.0,
        }
    )
    for variable in weather.VARIABLES:
        table[f"AAA_{variable}_previous_day2"] = 2.0
        table[f"AAA_{variable}_previous_day1"] = 1.0
        table[f"AAA_{variable}"] = 0.0
    return table


def test_the_hour_ending_at_midnight_closes_its_day():
    local_end = pd.Series(
        pd.to_datetime(["2025-07-04 01:00", "2025-07-04 23:00", "2025-07-05 00:00"])
    )

    assert delivery_date(local_end).tolist() == [pd.Timestamp("2025-07-04")] * 3


def test_calendar_is_read_from_the_start_of_the_hour():
    # Monday 7 July 2025: the hour ending 00:00 on Tuesday is Monday's last hour.
    calendar = calendar_features(
        pd.Series(pd.to_datetime(["2025-07-07 01:00", "2025-07-08 00:00"]))
    )

    assert calendar["hour"].tolist() == [0, 23]
    assert calendar["weekday"].tolist() == [0, 0]
    assert calendar["month"].tolist() == [7, 7]
    assert calendar["day_of_year"].tolist() == [188, 188]
    assert calendar["is_holiday"].tolist() == [0, 0]


def test_a_saturday_holiday_is_flagged_on_the_friday_it_is_observed():
    # 4 July 2026 is a Saturday; the federal holiday is observed on Friday 3 July.
    noon = pd.Series(pd.to_datetime(["2026-07-02 12:00", "2026-07-03 12:00", "2026-07-04 12:00"]))

    assert calendar_features(noon)["is_holiday"].tolist() == [0, 1, 0]


def test_each_lag_holds_the_demand_that_many_hours_earlier():
    features = build_features(hourly_table(), REGION)

    for lag in DEMAND_LAG_HOURS:
        column = features[f"demand_lag_{lag}h"]
        assert column.iloc[:lag].isna().all()
        assert (column.iloc[lag:] == features[TARGET].iloc[lag:] - lag).all()


def test_no_lag_is_newer_than_forecast_time_allows():
    assert min(DEMAND_LAG_HOURS) >= NEWEST_DEMAND_LAG_HOURS
    assert SEASONAL_NAIVE in feature_groups(REGION)["demand"]


def test_last_day_statistics_come_from_two_days_before():
    features = build_features(hourly_table(), REGION)
    day_6 = features[features["delivery_date"] == "2025-03-06"]
    day_4_demand = features.loc[features["delivery_date"] == "2025-03-04", TARGET]

    assert (day_6["demand_last_day_mean"] == day_4_demand.mean()).all()
    assert (day_6["demand_last_day_max"] == day_4_demand.max()).all()
    assert (day_6["demand_last_day_min"] == day_4_demand.min()).all()


def test_inputs_for_a_day_ignore_demand_not_known_when_it_is_forecast():
    """Forecasting 8 March at 10:00 on 7 March: demand from 7 March on is not known yet."""
    hourly = hourly_table()
    unknown_at_forecast_time = delivery_date(hourly["local_end"]) >= "2025-03-07"
    scrambled = hourly.copy()
    scrambled.loc[unknown_at_forecast_time, "demand_mw"] = -999.0
    inputs = [column for group in feature_groups(REGION).values() for column in group]

    def inputs_for_8_march(table: pd.DataFrame) -> pd.DataFrame:
        features = build_features(table, REGION)
        return features.loc[features["delivery_date"] == "2025-03-08", inputs]

    pd.testing.assert_frame_equal(inputs_for_8_march(hourly), inputs_for_8_march(scrambled))


@pytest.mark.parametrize(
    ("source", "value"),
    [("forecast_2_days_ahead", 2.0), ("forecast_1_day_ahead", 1.0), ("actual", 0.0)],
)
def test_weather_columns_keep_their_names_whatever_the_source(source, value):
    features = build_features(hourly_table(days=3), REGION, weather_source=source)

    weather_columns = feature_groups(REGION)["weather"]
    assert weather_columns == [f"AAA_{variable}" for variable in weather.VARIABLES]
    assert (features[weather_columns] == value).all(axis=None)


def test_the_default_weather_is_the_forecast_from_two_days_ahead():
    features = build_features(hourly_table(days=3), REGION)

    assert (features[feature_groups(REGION)["weather"]] == 2.0).all(axis=None)


def test_the_table_has_labels_then_every_input_and_nothing_else():
    features = build_features(hourly_table(days=3), REGION)
    inputs = [column for group in feature_groups(REGION).values() for column in group]

    assert list(features.columns) == [
        "utc_end",
        "local_end",
        "delivery_date",
        TARGET,
        OPERATOR_FORECAST,
        *inputs,
    ]
    assert TARGET not in inputs
    assert OPERATOR_FORECAST not in inputs
    assert len(features) == 3 * 24
