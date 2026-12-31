"""Turn the hourly table into model inputs: calendar, past demand and weather for each hour."""

import logging
from pathlib import Path

import pandas as pd
from pandas.tseries.holiday import USFederalHolidayCalendar

from dawnline.config import Region, current_region
from dawnline.data.hourly import hourly_table_path

logger = logging.getLogger(__name__)

PROCESSED_DIR = Path("data/processed")
ONE_HOUR = pd.Timedelta(hours=1)

# All of tomorrow is forecast at 10:00 Eastern today. By then EIA has yesterday's demand
# complete: it is collected again at 7:00 and "typically available by 10:00 a.m. eastern time"
# (eia.gov/electricity/930-content/about.html). So the newest demand an input may use is
# yesterday's, which is 48 hours before the same hour tomorrow.
NEWEST_DEMAND_LAG_HOURS = 48
# The same hour yesterday and a week ago. The 72-hour lag and yesterday's mean, maximum and
# minimum were inputs at first; models trained without them were as accurate on the 2025
# validation quarters (docs/PLAN.md, Phase 1).
DEMAND_LAG_HOURS = (48, 168)

# The plan's first baseline: tomorrow equals the same hour one week ago.
SEASONAL_NAIVE = "demand_lag_168h"
OPERATOR_FORECAST = "operator_forecast_mw"
TARGET = "demand_mw"

CALENDAR_FEATURES = ["hour", "weekday", "month", "day_of_year", "is_holiday"]

# Wind speed and cloud cover are downloaded but are not inputs: models trained without
# them were as accurate on the 2025 validation quarters (docs/PLAN.md, Phase 1). The
# downloads keep them, so they can be tried again.
WEATHER_INPUT_VARIABLES = ("temperature_2m", "dew_point_2m", "shortwave_radiation")

# Buildings warm up and cool down slowly, so demand follows the temperature of the last
# day, not only of the hour. Of 25 candidate features tried on the 2025 validation
# quarters, this one alone passed the rule for adding an input: it took the error from
# 4.51% to 4.10% (docs/PLAN.md, Phase 1).
REGION_TEMPERATURE_MEAN_HOURS = 24
REGION_TEMPERATURE_MEAN = f"region_temperature_mean_{REGION_TEMPERATURE_MEAN_HOURS}h"

# The weather columns have the same names whichever source fills them, so models trained on
# different sources take the same inputs. Only the 2-day forecast always exists at 10:00 the day
# before; the other two are for the Phase 1 experiments and could not feed a real forecast.
WEATHER_SOURCE_SUFFIXES = {
    "forecast_2_days_ahead": "_previous_day2",
    "forecast_1_day_ahead": "_previous_day1",
    "actual": "",
}
DEFAULT_WEATHER_SOURCE = "forecast_2_days_ahead"


def features_path(region: Region) -> Path:
    """Where the region's feature table is saved, relative to the working directory."""
    return PROCESSED_DIR / region.code / "features.parquet"


def delivery_date(local_end: pd.Series) -> pd.Series:
    """The local day each hour starts in, so the hour ending at midnight closes its day."""
    return (local_end - ONE_HOUR).dt.normalize()


def feature_groups(region: Region) -> dict[str, list[str]]:
    """The model's input columns by group, so an experiment can leave a whole group out."""
    return {
        "calendar": CALENDAR_FEATURES,
        "demand": [f"demand_lag_{lag}h" for lag in DEMAND_LAG_HOURS],
        "weather": [
            f"{station.code}_{variable}"
            for station in region.weather_stations
            for variable in WEATHER_INPUT_VARIABLES
        ]
        + [REGION_TEMPERATURE_MEAN],
    }


def calendar_features(local_end: pd.Series) -> pd.DataFrame:
    """Hour (0 to 23), weekday (Monday is 0), month, day of year and holiday flag, in local time."""
    hour_start = local_end - ONE_HOUR
    day = hour_start.dt.normalize()
    # US federal holidays on the day they are observed: a Saturday holiday moves to Friday.
    # pandas' calendar matched the Office of Personnel Management's list for 2024 to 2027.
    # State holidays are not included.
    holidays = USFederalHolidayCalendar().holidays(day.min(), day.max())
    return pd.DataFrame(
        {
            "hour": hour_start.dt.hour,
            "weekday": hour_start.dt.day_of_week,
            "month": hour_start.dt.month,
            "day_of_year": hour_start.dt.day_of_year,
            "is_holiday": day.isin(holidays).astype("int8"),
        }
    )


def demand_features(hourly: pd.DataFrame) -> pd.DataFrame:
    """Demand in MW at each fixed lag before the hour."""
    demand_at = hourly.set_index("utc_end")[TARGET]
    features = {
        f"demand_lag_{lag}h": demand_at.reindex(
            hourly["utc_end"] - pd.Timedelta(hours=lag)
        ).to_numpy()
        for lag in DEMAND_LAG_HOURS
    }
    return pd.DataFrame(features, index=hourly.index)


def weather_features(hourly: pd.DataFrame, region: Region, source: str) -> pd.DataFrame:
    """Each station's weather from one source, plus the region's recent mean temperature (°C)."""
    suffix = WEATHER_SOURCE_SUFFIXES[source]
    generic_names = {
        f"{station.code}_{variable}{suffix}": f"{station.code}_{variable}"
        for station in region.weather_stations
        for variable in WEATHER_INPUT_VARIABLES
    }
    stations = hourly[list(generic_names)].rename(columns=generic_names)
    region_temperature = stations[
        [f"{station.code}_temperature_2m" for station in region.weather_stations]
    ].mean(axis=1)
    # The window is measured in time, not in rows, and must be full: a missing hour then
    # leaves the mean empty instead of quietly averaging hours from further back.
    recent_mean = (
        region_temperature.set_axis(hourly["utc_end"])
        .rolling(f"{REGION_TEMPERATURE_MEAN_HOURS}h", min_periods=REGION_TEMPERATURE_MEAN_HOURS)
        .mean()
    )
    return stations.assign(**{REGION_TEMPERATURE_MEAN: recent_mean.to_numpy()})


def build_features(
    hourly: pd.DataFrame, region: Region, weather_source: str = DEFAULT_WEATHER_SOURCE
) -> pd.DataFrame:
    """One row per hour: times, the target and operator forecast in MW, then the model's inputs."""
    labels = pd.DataFrame(
        {
            "utc_end": hourly["utc_end"],
            "local_end": hourly["local_end"],
            "delivery_date": delivery_date(hourly["local_end"]),
            TARGET: hourly[TARGET],
            OPERATOR_FORECAST: hourly["forecast_mw"],
        }
    )
    return pd.concat(
        [
            labels,
            calendar_features(hourly["local_end"]),
            demand_features(hourly),
            weather_features(hourly, region, weather_source),
        ],
        axis=1,
    )


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    region = current_region()
    hourly_path = hourly_table_path(region)
    if not hourly_path.exists():
        raise SystemExit(
            f"error: {hourly_path} not found. Build it first: uv run python -m dawnline.data.hourly"
        )
    features = build_features(pd.read_parquet(hourly_path), region)
    path = features_path(region)
    path.parent.mkdir(parents=True, exist_ok=True)
    features.to_parquet(path, index=False)
    inputs = sum(len(columns) for columns in feature_groups(region).values())
    logger.info("saved %s: %s rows, %s model inputs", path, f"{len(features):,}", inputs)


if __name__ == "__main__":
    main()
