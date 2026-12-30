"""What valid demand and weather data looks like; data that breaks a rule stops the pipeline."""

import logging
import sys

import pandas as pd
import pandera.pandas as pa

from dawnline.config import Region, current_region
from dawnline.data import eia, weather
from dawnline.data.snapshots import latest_snapshot
from dawnline.data.weather import Dataset

logger = logging.getLogger(__name__)

# pandas 3 parses text timestamps to microseconds, so every time column has that unit.
UTC_HOUR = pd.DatetimeTZDtype(unit="us", tz="UTC")
LOCAL_HOUR = "datetime64[us]"
ONE_HOUR = pd.Timedelta(hours=1)

# Our choice. Measured on 2024 to 2026: ISNE has 0.03% of its demand hours empty, and the worst
# of the five regions compared, CISO, 0.58%.
MAX_EMPTY_SHARE = 0.01

# Rough physical limits, far outside normal weather, so they catch a wrong unit or a corrupt
# value and nothing else. Cloud cover may pass 0 and 100 because Open-Meteo's own values run
# from -1 to 101 in the 2024 to 2026 files. Sunlight above the atmosphere is about 1,361 W/m2.
PLAUSIBLE_WEATHER = {
    "temperature_2m": (-90, 60),  # C
    "dew_point_2m": (-90, 40),  # C
    "wind_speed_10m": (0, 400),  # km/h
    "cloud_cover": (-5, 105),  # %
    "shortwave_radiation": (0, 1400),  # W/m2
}


def hours_are_consecutive(times: pd.Series) -> bool:
    """True if each time is exactly one hour after the one before it."""
    return bool(times.diff().dropna().eq(ONE_HOUR).all())


def empty_share_before_tail(values: pd.Series) -> float:
    """Share of empty values, leaving out the newest hours the source has not published yet."""
    published = values.loc[: values.last_valid_index()]
    return float(published.isna().mean())


def empty_only_before_first_value(values: pd.Series) -> bool:
    """True if the series has a value in every row from its first value on."""
    first = values.first_valid_index()
    return first is not None and bool(values.loc[first:].notna().all())


def demand_schema(region: Region) -> pa.DataFrameSchema:
    """The rules for what eia.load_demand returns for this region."""
    plausible = pa.Check.in_range(*region.plausible_demand_mw)

    def local_matches_utc(demand: pd.DataFrame) -> bool:
        local = demand["utc_end"].dt.tz_convert(region.time_zone).dt.tz_localize(None)
        return bool((local == demand["local_end"]).all())

    def few_empty(column: str) -> pa.Check:
        return pa.Check(
            lambda demand: empty_share_before_tail(demand[column]) <= MAX_EMPTY_SHARE,
            error=f"more than {MAX_EMPTY_SHARE:.0%} of {column} is empty",
        )

    return pa.DataFrameSchema(
        {
            "region": pa.Column(str, pa.Check.equal_to(region.code)),
            "utc_end": pa.Column(UTC_HOUR),
            "local_end": pa.Column(LOCAL_HOUR),
            "demand_mw": pa.Column(float, plausible, nullable=True),
            "forecast_mw": pa.Column(float, plausible, nullable=True),
        },
        checks=[
            pa.Check(
                lambda demand: hours_are_consecutive(demand["utc_end"]),
                error="an hour is missing or out of order",
            ),
            pa.Check(local_matches_utc, error=f"local_end is not utc_end in {region.time_zone}"),
            few_empty("demand_mw"),
            few_empty("forecast_mw"),
        ],
        unique=["utc_end"],
        strict=True,
    )


def weather_schema(dataset: Dataset, region: Region) -> pa.DataFrameSchema:
    """The rules for what weather.load_weather returns for this dataset and region."""
    stations = [station.code for station in region.weather_stations]
    series = list(dataset.hourly_series)

    def same_hours_everywhere(frame: pd.DataFrame) -> bool:
        first_and_last = frame.groupby("station")["utc_time"].agg(["min", "max"])
        return bool(first_and_last.nunique().eq(1).all())

    checks = [
        pa.Check(
            lambda frame: set(frame["station"]) == set(stations), error="a station is missing"
        ),
        pa.Check(
            lambda frame: bool(
                frame.groupby("station")["utc_time"].apply(hours_are_consecutive).all()
            ),
            error="a station has an hour missing or out of order",
        ),
        pa.Check(same_hours_everywhere, error="the stations do not cover the same hours"),
    ]
    if dataset.history_starts_empty:
        checks.append(
            pa.Check(
                lambda frame: bool(
                    frame.groupby("station")[series]
                    .agg(empty_only_before_first_value)
                    .all(axis=None)
                ),
                error="a series has an empty hour after its first value",
            )
        )

    columns = {
        "station": pa.Column(str, pa.Check.isin(stations)),
        "utc_time": pa.Column(UTC_HOUR),
    }
    for name in series:
        variable = name.split("_previous_day")[0]
        columns[name] = pa.Column(
            float,
            pa.Check.in_range(*PLAUSIBLE_WEATHER[variable]),
            nullable=dataset.history_starts_empty,
        )
    return pa.DataFrameSchema(columns, checks=checks, unique=["station", "utc_time"], strict=True)


def broken_rules(frame: pd.DataFrame, schema: pa.DataFrameSchema) -> pd.DataFrame:
    """One row per rule the frame breaks, with a count and an example value; empty if valid."""
    try:
        schema.validate(frame, lazy=True)
    except pa.errors.SchemaErrors as errors:
        return (
            errors.failure_cases.groupby(["column", "check"], dropna=False)
            .agg(failures=("failure_case", "size"), example=("failure_case", "first"))
            .reset_index()
        )
    return pd.DataFrame(columns=["column", "check", "failures", "example"])


def validated(frame: pd.DataFrame, schema: pa.DataFrameSchema) -> pd.DataFrame:
    """The frame itself if it breaks no rule; raises ValueError listing the rules it breaks."""
    broken = broken_rules(frame, schema)
    if not broken.empty:
        raise ValueError(f"The data breaks these rules:\n{broken.to_string(index=False)}")
    return frame


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    region = current_region()
    try:
        eia_dir = latest_snapshot(eia.SOURCE)
        weather_dir = latest_snapshot(weather.SOURCE)
    except FileNotFoundError as error:
        # A missing download is the reader's next step, not a fault, so no traceback.
        raise SystemExit(f"error: {error}") from None
    datasets = {
        f"demand ({eia_dir})": (eia.load_demand(eia_dir, region), demand_schema(region)),
        **{
            f"{dataset.name} weather ({weather_dir})": (
                weather.load_weather(weather_dir, dataset, region),
                weather_schema(dataset, region),
            )
            for dataset in (weather.FORECAST, weather.ACTUAL)
        },
    }
    any_broken = False
    for name, (frame, schema) in datasets.items():
        broken = broken_rules(frame, schema)
        if broken.empty:
            logger.info("PASS  %s: %s rows", name, f"{len(frame):,}")
        else:
            any_broken = True
            logger.info("FAIL  %s\n%s", name, broken.to_string(index=False))
    sys.exit(1 if any_broken else 0)


if __name__ == "__main__":
    main()
