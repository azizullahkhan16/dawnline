import pandas as pd
import pytest

from dawnline.config import Region
from dawnline.data.hourly import build_hourly_table, hourly_table_path, weather_by_hour


def utc_hours(start: str, hours: int) -> pd.DatetimeIndex:
    return pd.date_range(start, periods=hours, freq="h", tz="UTC").as_unit("us")


def demand_for(hours: pd.DatetimeIndex) -> pd.DataFrame:
    return pd.DataFrame({"utc_end": hours, "demand_mw": [2_000.0 + n for n in range(len(hours))]})


def station_hours(station: str, hours: pd.DatetimeIndex, series: str, first: float) -> pd.DataFrame:
    values = [first + n for n in range(len(hours))]
    return pd.DataFrame({"station": station, "utc_time": hours, series: values})


def test_each_station_gets_its_own_columns():
    hours = utc_hours("2025-01-01 07:00", 2)
    both = pd.concat(
        [
            station_hours("AAA", hours, "temperature_2m", first=1.0),
            station_hours("BBB", hours, "temperature_2m", first=10.0),
        ]
    )

    by_hour = weather_by_hour(both)

    assert list(by_hour.columns) == ["AAA_temperature_2m", "BBB_temperature_2m"]
    assert by_hour.loc[hours[1]].tolist() == [2.0, 11.0]


def test_weather_sits_beside_the_demand_hour_ending_at_its_time():
    demand = demand_for(utc_hours("2025-01-01 06:00", 3))
    weather_hours = utc_hours("2025-01-01 07:00", 2)
    forecast = station_hours("AAA", weather_hours, "temperature_2m_previous_day2", first=1.0)
    actual = station_hours("AAA", weather_hours, "temperature_2m", first=5.0)

    table = build_hourly_table(demand, forecast, actual)

    assert list(table.columns) == [
        "utc_end",
        "demand_mw",
        "AAA_temperature_2m_previous_day2",
        "AAA_temperature_2m",
    ]
    assert table["utc_end"].tolist() == demand["utc_end"].tolist()
    assert table["demand_mw"].tolist() == [2_000.0, 2_001.0, 2_002.0]
    assert pd.isna(table["AAA_temperature_2m"].iloc[0])
    assert table["AAA_temperature_2m"].tolist()[1:] == [5.0, 6.0]
    assert table["AAA_temperature_2m_previous_day2"].tolist()[1:] == [1.0, 2.0]


def test_a_repeated_demand_hour_stops_the_join():
    hours = utc_hours("2025-01-01 07:00", 2)
    demand = demand_for(hours.append(hours[:1]))
    forecast = station_hours("AAA", hours, "temperature_2m_previous_day2", first=1.0)
    actual = station_hours("AAA", hours, "temperature_2m", first=5.0)

    with pytest.raises(pd.errors.MergeError):
        build_hourly_table(demand, forecast, actual)


def test_the_table_is_saved_under_its_regions_code():
    region = Region("TEST", "Test region", "UTC", (1_000, 5_000), ())

    assert hourly_table_path(region).as_posix() == "data/interim/TEST/hourly.parquet"
