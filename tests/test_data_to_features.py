"""The README's data commands run one after another on small files made like the real downloads."""

import json

import pandas as pd
import pytest

from dawnline.config import REGION_ENV_VAR, REGIONS, Region, WeatherStation
from dawnline.data import checks, hourly, weather
from dawnline.data.eia import EIA_TIME_FORMAT
from dawnline.features import build
from dawnline.training import evaluate, feature_analysis, train, tune

REGION = Region(
    code="TEST",
    name="Test region",
    time_zone="America/New_York",
    plausible_demand_mw=(1_000, 5_000),
    weather_stations=(WeatherStation("AAA", "Place A", 42.5, -71.25),),
)
# Eight days: the last is the first whose rows have the demand of one week before.
HOURS = pd.date_range("2025-03-01 06:00", periods=8 * 24, freq="h", tz="UTC")
LAST = len(HOURS) - 1
FIRST_DEMAND_MW = 2_000
FIRST_OPERATOR_FORECAST_MW = 2_100
ACTUAL_WEATHER = 10.0
FORECAST_1_DAY_AHEAD = 11.0
FIRST_FORECAST_2_DAYS_AHEAD = 12.0


def write_downloads(root, demand_mw=None):
    """Files named and laid out as the two download commands save them."""
    if demand_mw is None:
        demand_mw = [FIRST_DEMAND_MW + n for n in range(len(HOURS))]
    eia_dir = root / "data" / "raw" / "eia930" / "2025-03-10"
    eia_dir.mkdir(parents=True)
    pd.DataFrame(
        {
            "Balancing Authority": "TEST",
            "Local Time at End of Hour": HOURS.tz_convert(REGION.time_zone).strftime(
                EIA_TIME_FORMAT
            ),
            "UTC Time at End of Hour": HOURS.strftime(EIA_TIME_FORMAT),
            "Demand (MW)": demand_mw,
            "Demand Forecast (MW)": [FIRST_OPERATOR_FORECAST_MW + n for n in range(len(HOURS))],
        }
    ).to_csv(eia_dir / "EIA930_BALANCE_2025_Jan_Jun.csv", index=False)

    times = HOURS.strftime("%Y-%m-%dT%H:%M").tolist()
    forecast = {"time": times}
    for variable in weather.VARIABLES:
        forecast[f"{variable}_previous_day1"] = [FORECAST_1_DAY_AHEAD] * len(HOURS)
        forecast[f"{variable}_previous_day2"] = [
            FIRST_FORECAST_2_DAYS_AHEAD + n / 100 for n in range(len(HOURS))
        ]
    actual = {"time": times} | dict.fromkeys(weather.VARIABLES, [ACTUAL_WEATHER] * len(HOURS))
    for dataset, series in ((weather.FORECAST, forecast), (weather.ACTUAL, actual)):
        folder = root / "data" / "raw" / "openmeteo" / "2025-03-10" / dataset.name
        folder.mkdir(parents=True)
        (folder / "AAA_2025-03-01_2025-03-09.json").write_text(json.dumps({"hourly": series}))


@pytest.fixture
def repo_root(tmp_path, monkeypatch):
    """An empty folder standing in for the repository's root, with TEST as the region."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setitem(REGIONS, "TEST", REGION)
    monkeypatch.setenv(REGION_ENV_VAR, "TEST")
    return tmp_path


def test_downloads_become_model_inputs_through_the_readme_commands(repo_root):
    write_downloads(repo_root)

    with pytest.raises(SystemExit) as checks_exit:
        checks.main()
    hourly.main()
    build.main()

    assert checks_exit.value.code == 0
    features = pd.read_parquet(build.features_path(REGION))
    inputs = [column for group in build.feature_groups(REGION).values() for column in group]
    assert list(features.columns) == [
        "utc_end",
        "local_end",
        "delivery_date",
        build.TARGET,
        build.OPERATOR_FORECAST,
        *inputs,
    ]
    assert len(features) == len(HOURS)
    last_hour = features.iloc[-1]
    assert last_hour["utc_end"] == HOURS[-1]
    assert last_hour[build.TARGET] == FIRST_DEMAND_MW + LAST
    assert last_hour[build.OPERATOR_FORECAST] == FIRST_OPERATOR_FORECAST_MW + LAST
    assert last_hour["demand_lag_48h"] == FIRST_DEMAND_MW + LAST - 48
    assert last_hour["demand_lag_168h"] == FIRST_DEMAND_MW + LAST - 168
    assert last_hour["AAA_temperature_2m"] == FIRST_FORECAST_2_DAYS_AHEAD + LAST / 100
    assert features[inputs].iloc[-24:].notna().all(axis=None)


def test_data_that_breaks_a_rule_stops_before_anything_is_saved(repo_root):
    impossible = [FIRST_DEMAND_MW] * (len(HOURS) - 1) + [99_999]
    write_downloads(repo_root, demand_mw=impossible)

    with pytest.raises(SystemExit) as checks_exit:
        checks.main()
    with pytest.raises(ValueError, match="in_range"):
        hourly.main()

    assert checks_exit.value.code == 1
    assert not hourly.hourly_table_path(REGION).exists()


@pytest.mark.parametrize(
    ("command", "next_step"),
    [
        (checks.main, "Get the data"),
        (hourly.main, "Get the data"),
        (build.main, "dawnline.data.hourly"),
        (evaluate.main, "dawnline.features.build"),
        (lambda: train.main([]), "dawnline.features.build"),
        (lambda: train.main(["--weather-source", "actual"]), "dawnline.data.hourly"),
        (lambda: feature_analysis.main([]), "dawnline.features.build"),
        (lambda: tune.main([]), "dawnline.features.build"),
    ],
    ids=[
        "checks",
        "hourly",
        "features",
        "evaluate",
        "train",
        "train on actual weather",
        "feature analysis",
        "tune",
    ],
)
def test_a_command_run_before_its_input_exists_names_the_step_to_run_first(
    repo_root, command, next_step
):
    with pytest.raises(SystemExit, match=next_step):
        command()
