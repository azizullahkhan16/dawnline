import pandas as pd
import pytest

from dawnline.config import Region, WeatherStation
from dawnline.data.checks import MAX_EMPTY_SHARE, broken_rules, demand_schema, weather_schema
from dawnline.data.weather import ACTUAL, FORECAST

REGION = Region(
    code="TEST",
    name="Test region",
    time_zone="America/New_York",
    plausible_demand_mw=(1_000, 5_000),
    weather_stations=(
        WeatherStation("AAA", "Place A", 42.5, -71.25),
        WeatherStation("BBB", "Place B", 41.0, -73.0),
    ),
)
HOUR_MISSING = "an hour is missing or out of order"
DUPLICATE = "multiple_fields_uniqueness"
TOO_EMPTY = f"more than {MAX_EMPTY_SHARE:.0%} of demand_mw is empty"


def valid_demand(hours: int = 400) -> pd.DataFrame:
    # Starts the day before US clocks moved forward in 2025, so the local-time rule is tested
    # across a clock change.
    utc_end = pd.date_range("2025-03-08 06:00", periods=hours, freq="h", tz="UTC").as_unit("us")
    return pd.DataFrame(
        {
            "region": "TEST",
            "utc_end": utc_end,
            "local_end": utc_end.tz_convert(REGION.time_zone).tz_localize(None),
            "demand_mw": 2_000.0,
            "forecast_mw": 2_100.0,
        }
    )


def valid_weather(dataset, hours: int = 48) -> pd.DataFrame:
    times = pd.date_range("2025-01-01", periods=hours, freq="h", tz="UTC").as_unit("us")
    one_station = {"utc_time": times, **dict.fromkeys(dataset.hourly_series, 10.0)}
    return pd.concat(
        [pd.DataFrame({"station": code, **one_station}) for code in ("AAA", "BBB")],
        ignore_index=True,
    )


def rules_broken_by(frame: pd.DataFrame, schema) -> set[str]:
    return set(broken_rules(frame, schema)["check"])


def test_valid_demand_breaks_no_rule():
    assert broken_rules(valid_demand(), demand_schema(REGION)).empty


def test_demand_outside_the_plausible_range_is_caught():
    demand = valid_demand()
    demand.loc[5, "demand_mw"] = -5.0
    demand.loc[6, "forecast_mw"] = 9_999.0

    broken = broken_rules(demand, demand_schema(REGION))

    assert set(broken["column"]) == {"demand_mw", "forecast_mw"}
    assert set(broken["check"]) == {"in_range(1000, 5000)"}


def test_a_missing_hour_is_caught():
    demand = valid_demand().drop(index=10).reset_index(drop=True)

    assert rules_broken_by(demand, demand_schema(REGION)) == {HOUR_MISSING}


def test_a_repeated_hour_is_caught():
    demand = valid_demand()
    demand = pd.concat([demand, demand.iloc[[20]]], ignore_index=True)

    assert DUPLICATE in rules_broken_by(demand, demand_schema(REGION))


def test_local_time_that_ignores_the_clock_change_is_caught():
    demand = valid_demand()
    demand["local_end"] = demand["utc_end"].dt.tz_localize(None) - pd.Timedelta(hours=5)

    assert rules_broken_by(demand, demand_schema(REGION)) == {
        "local_end is not utc_end in America/New_York"
    }


def test_times_without_a_time_zone_are_caught():
    demand = valid_demand()
    demand["utc_end"] = demand["utc_end"].dt.tz_localize(None)

    assert "dtype('datetime64[us, UTC]')" in rules_broken_by(demand, demand_schema(REGION))


def test_another_regions_rows_are_caught():
    demand = valid_demand()
    demand.loc[0, "region"] = "ELSE"

    assert rules_broken_by(demand, demand_schema(REGION)) == {"equal_to(TEST)"}


def test_an_unexpected_column_is_caught():
    demand = valid_demand().assign(extra=1)

    assert rules_broken_by(demand, demand_schema(REGION)) == {"column_in_schema"}


@pytest.mark.parametrize(("empty_hours", "expected"), [(3, set()), (5, {TOO_EMPTY})])
def test_a_few_empty_demand_hours_are_allowed_but_not_many(empty_hours, expected):
    demand = valid_demand(hours=400)
    demand.loc[100 : 100 + empty_hours - 1, "demand_mw"] = None

    assert rules_broken_by(demand, demand_schema(REGION)) == expected


def test_hours_not_published_yet_do_not_count_as_empty():
    demand = valid_demand(hours=400)
    demand.loc[376:, "demand_mw"] = None

    assert broken_rules(demand, demand_schema(REGION)).empty


@pytest.mark.parametrize("dataset", [FORECAST, ACTUAL], ids=lambda dataset: dataset.name)
def test_valid_weather_breaks_no_rule(dataset):
    assert broken_rules(valid_weather(dataset), weather_schema(dataset, REGION)).empty


def test_a_missing_station_is_caught():
    weather = valid_weather(ACTUAL)
    weather = weather[weather["station"] == "AAA"]

    assert rules_broken_by(weather, weather_schema(ACTUAL, REGION)) == {"a station is missing"}


def test_a_station_with_a_missing_hour_is_caught():
    weather = valid_weather(ACTUAL).drop(index=10).reset_index(drop=True)

    assert rules_broken_by(weather, weather_schema(ACTUAL, REGION)) == {
        "a station has an hour missing or out of order"
    }


def test_stations_covering_different_hours_are_caught():
    weather = valid_weather(ACTUAL).iloc[:-1]

    assert rules_broken_by(weather, weather_schema(ACTUAL, REGION)) == {
        "the stations do not cover the same hours"
    }


def test_weather_outside_physical_limits_is_caught():
    weather = valid_weather(ACTUAL)
    weather.loc[3, "cloud_cover"] = 150.0

    broken = broken_rules(weather, weather_schema(ACTUAL, REGION))

    assert broken[["column", "check"]].values.tolist() == [["cloud_cover", "in_range(-5, 105)"]]


def test_forecasts_may_be_empty_at_the_start_but_not_later():
    schema = weather_schema(FORECAST, REGION)
    series = FORECAST.hourly_series[0]
    empty_start = valid_weather(FORECAST)
    empty_start.loc[empty_start["utc_time"] < "2025-01-01 12:00+00:00", series] = None
    hole = valid_weather(FORECAST)
    hole.loc[30, series] = None

    assert broken_rules(empty_start, schema).empty
    assert rules_broken_by(hole, schema) == {"a series has an empty hour after its first value"}


def test_actual_weather_may_not_be_empty_anywhere():
    weather = valid_weather(ACTUAL)
    weather.loc[0, "temperature_2m"] = None

    assert rules_broken_by(weather, weather_schema(ACTUAL, REGION)) == {"not_nullable"}
