import numpy as np
import pandas as pd
import pytest

from dawnline.config import REGION_ENV_VAR, REGIONS, Region, WeatherStation
from dawnline.data import weather
from dawnline.data.hourly import hourly_table_path
from dawnline.features.build import build_features, features_path

# Each weather source holds the day's temperature plus its own offset, so a table shows which
# source it was built from.
SOURCE_OFFSETS = {"_previous_day2": 0.0, "_previous_day1": 100.0, "": 200.0}


@pytest.fixture(scope="session")
def region() -> Region:
    return Region(
        code="TEST",
        name="Test region",
        time_zone="America/New_York",
        plausible_demand_mw=(1_000, 5_000),
        weather_stations=(WeatherStation("AAA", "Place A", 42.5, -71.25),),
    )


@pytest.fixture(scope="session")
def hourly(region) -> pd.DataFrame:
    """Two years and a month of hours where demand follows the hour and the day's temperature."""
    utc_end = pd.date_range("2024-01-01 06:00", "2026-02-01 05:00", freq="h", tz="UTC")
    local_end = utc_end.tz_convert(region.time_zone).tz_localize(None)
    # One temperature per day with no pattern from week to week, so last week's demand is a
    # poor guide and only a model that reads the temperature can forecast well.
    days = local_end.normalize()
    daily_temperature = pd.Series(
        np.random.default_rng(seed=0).uniform(-10, 30, size=days.nunique()), index=days.unique()
    )
    temperature = daily_temperature.reindex(days).to_numpy()
    demand = 2_000 + 20 * local_end.hour + 25 * temperature
    table = pd.DataFrame(
        {
            "utc_end": utc_end,
            "local_end": local_end,
            "demand_mw": demand,
            "forecast_mw": demand * 1.02,
        }
    )
    for variable in weather.VARIABLES:
        for suffix, offset in SOURCE_OFFSETS.items():
            table[f"AAA_{variable}{suffix}"] = temperature + offset
    return table


@pytest.fixture(scope="session")
def features(hourly, region) -> pd.DataFrame:
    return build_features(hourly, region)


@pytest.fixture(scope="module")
def repo_root(hourly, features, region, tmp_path_factory):
    """A folder standing in for the repository's root, with its own MLflow store.

    Shared by a module's tests because creating an MLflow database takes several seconds.
    """
    root = tmp_path_factory.mktemp("repo")
    with pytest.MonkeyPatch.context() as patch:
        patch.chdir(root)
        patch.setitem(REGIONS, region.code, region)
        patch.setenv(REGION_ENV_VAR, region.code)
        patch.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{(root / 'mlflow.db').as_posix()}")
        for table, path in ((hourly, hourly_table_path(region)), (features, features_path(region))):
            path.parent.mkdir(parents=True)
            table.to_parquet(path, index=False)
        yield root
