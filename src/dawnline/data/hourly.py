"""Join demand and weather into one table with a row per hour, saved as Parquet."""

import logging
from pathlib import Path

import pandas as pd

from dawnline.config import Region, current_region
from dawnline.data import eia, weather
from dawnline.data.checks import demand_schema, validated, weather_schema
from dawnline.data.snapshots import latest_snapshot

logger = logging.getLogger(__name__)

INTERIM_DIR = Path("data/interim")


def hourly_table_path(region: Region) -> Path:
    """Where the region's hourly table is saved, relative to the working directory."""
    return INTERIM_DIR / region.code / "hourly.parquet"


def weather_by_hour(station_hours: pd.DataFrame) -> pd.DataFrame:
    """One row per hour, indexed by `utc_time`, with a column `<station>_<series>` for each pair."""
    by_hour = station_hours.pivot(index="utc_time", columns="station")
    by_hour.columns = [f"{station}_{series}" for series, station in by_hour.columns]
    return by_hour


def build_hourly_table(
    demand: pd.DataFrame, forecast_weather: pd.DataFrame, actual_weather: pd.DataFrame
) -> pd.DataFrame:
    """Every demand hour with all stations' weather beside it; empty where there is no weather."""
    table = demand
    for station_hours in (forecast_weather, actual_weather):
        # Both sources stamp the end of the hour. EIA uses "hour ending" times, and Open-Meteo's
        # radiation is the mean of the hour before its stamp. Its other values are readings at
        # the stamp, so the demand of 06:00 to 07:00 sits beside the 07:00 temperature.
        table = table.join(weather_by_hour(station_hours), on="utc_end", validate="one_to_one")
    return table


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    region = current_region()
    try:
        eia_dir = latest_snapshot(eia.SOURCE)
        weather_dir = latest_snapshot(weather.SOURCE)
    except FileNotFoundError as error:
        # A missing download is the reader's next step, not a fault, so no traceback.
        raise SystemExit(f"error: {error}") from None
    logger.info("demand from %s, weather from %s", eia_dir, weather_dir)

    demand = validated(eia.load_demand(eia_dir, region), demand_schema(region))
    forecast_weather, actual_weather = (
        validated(
            weather.load_weather(weather_dir, dataset, region), weather_schema(dataset, region)
        )
        for dataset in (weather.FORECAST, weather.ACTUAL)
    )
    table = build_hourly_table(demand, forecast_weather, actual_weather)

    path = hourly_table_path(region)
    path.parent.mkdir(parents=True, exist_ok=True)
    table.to_parquet(path, index=False)
    logger.info("saved %s: %s rows, %s columns", path, f"{len(table):,}", len(table.columns))


if __name__ == "__main__":
    main()
