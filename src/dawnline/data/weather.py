"""Download hourly weather for the region's stations from Open-Meteo, saved exactly as returned."""

import argparse
import json
import logging
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import pandas as pd

from dawnline.config import Region, WeatherStation, current_region
from dawnline.data.snapshots import RAW_DIR

logger = logging.getLogger(__name__)

SOURCE = "openmeteo"

# What ISO New England's own load forecast reads at each station: temperature, dew point, wind
# speed and cloud cover, plus the irradiance it added in 2023 (ISO-NE, "Expanded Weather
# Analytics", 15 August 2023, slide 18).
VARIABLES = (
    "temperature_2m",
    "dew_point_2m",
    "wind_speed_10m",
    "cloud_cover",
    "shortwave_radiation",
)

# Days between a forecast being issued and the hour it is for. Tomorrow's hours are 14 to 38
# hours away when the daily forecast runs in the morning, so only the 2-day forecast is sure
# to have existed in time. The 1-day one is kept to measure what that caution costs.
FORECAST_LEAD_DAYS = (1, 2)


@dataclass(frozen=True)
class Dataset:
    """One Open-Meteo API; `name` is the folder its files are saved in."""

    name: str
    endpoint: str
    hourly_series: tuple[str, ...]
    history_starts_empty: bool


# Each hour as it was predicted some days earlier. Open-Meteo's similarly named Historical
# Forecast API is not that: it joins the first hours of every model run, so it is close to
# actual weather and would leak it into training. Open-Meteo keeps most models' earlier
# predictions from January 2024 only, so hours before that come back empty.
FORECAST = Dataset(
    name="forecast",
    endpoint="https://previous-runs-api.open-meteo.com/v1/forecast",
    hourly_series=tuple(
        f"{variable}_previous_day{lead}" for variable in VARIABLES for lead in FORECAST_LEAD_DAYS
    ),
    history_starts_empty=True,
)
ACTUAL = Dataset(
    name="actual",
    endpoint="https://archive-api.open-meteo.com/v1/archive",
    hourly_series=VARIABLES,
    history_starts_empty=False,
)

REQUEST_TIMEOUT_SECONDS = 120

# Open-Meteo's free tier allows 600 calls a minute and counts a long request as several. One
# station-year measured 26 calls for the forecasts and 13 for actual weather. Four seconds
# apart is at most 15 requests, about 390 calls, a minute.
SECONDS_BETWEEN_REQUESTS = 4


def calendar_year_spans(start: date, end: date) -> Iterator[tuple[date, date]]:
    """Split start to end (both included) into pieces that each stay inside one calendar year."""
    for year in range(start.year, end.year + 1):
        yield max(start, date(year, 1, 1)), min(end, date(year, 12, 31))


def request_url(dataset: Dataset, station: WeatherStation, start: date, end: date) -> str:
    """The Open-Meteo URL for one station's hourly series; start and end are UTC days, included."""
    query = urllib.parse.urlencode(
        {
            "latitude": station.latitude,
            "longitude": station.longitude,
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "hourly": ",".join(dataset.hourly_series),
            "timezone": "GMT",
        },
        safe=",",
    )
    return f"{dataset.endpoint}?{query}"


def http_get(url: str) -> bytes:
    """The body of a GET request; raises RuntimeError with the server's reason on an HTTP error."""
    try:
        with urllib.request.urlopen(url, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            return response.read()
    except urllib.error.HTTPError as error:
        reason = error.read().decode(errors="replace")
        raise RuntimeError(f"HTTP {error.code} from {url}: {reason}") from error


def download_weather(
    region: Region,
    start: date,
    end: date,
    snapshot_dir: Path,
    fetch: Callable[[str], bytes] = http_get,
    sleep: Callable[[float], None] = time.sleep,
) -> list[Path]:
    """Save forecast and actual weather (UTC hours) under snapshot_dir; returns the new files."""
    if start > end:
        raise ValueError(f"start {start} is after end {end}")
    saved = []
    for dataset in (FORECAST, ACTUAL):
        for station in region.weather_stations:
            # One request per calendar year: small enough for the minute limit, and a run that
            # stops halfway loses one request, because files already saved are not fetched again.
            for span_start, span_end in calendar_year_spans(start, end):
                path = snapshot_dir / dataset.name / f"{station.code}_{span_start}_{span_end}.json"
                if path.exists():
                    logger.info("kept  %s", path)
                    continue
                body = fetch(request_url(dataset, station, span_start, span_end))
                path.parent.mkdir(parents=True, exist_ok=True)
                # Written under another name first: a file cut short by a crash would otherwise
                # be taken as done on the next run.
                partial = path.with_suffix(".partial")
                partial.write_bytes(body)
                partial.replace(path)
                logger.info("saved %s", path)
                saved.append(path)
                sleep(SECONDS_BETWEEN_REQUESTS)
    return saved


def load_weather(snapshot_dir: Path, dataset: Dataset, region: Region) -> pd.DataFrame:
    """One row per station and hour, oldest first; `utc_time` is UTC; units are C, km/h, %, W/m2."""
    frames = []
    for station in region.weather_stations:
        for path in sorted((snapshot_dir / dataset.name).glob(f"{station.code}_*.json")):
            hourly = pd.DataFrame(json.loads(path.read_text())["hourly"])
            hourly.insert(0, "station", station.code)
            frames.append(hourly)
    if not frames:
        raise FileNotFoundError(f"No {dataset.name} files for {region.code} in {snapshot_dir}")
    weather = pd.concat(frames, ignore_index=True).rename(columns={"time": "utc_time"})
    weather["utc_time"] = pd.to_datetime(weather["utc_time"], utc=True)
    # Cloud cover arrives as whole numbers, so without this its type would depend on whether a
    # file happens to hold an empty value.
    series = list(dataset.hourly_series)
    weather[series] = weather[series].astype("float64")
    return weather.sort_values(["station", "utc_time"], ignore_index=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", type=date.fromisoformat, required=True, help="first UTC day")
    parser.add_argument("--end", type=date.fromisoformat, required=True, help="last UTC day")
    parser.add_argument(
        "--snapshot-dir",
        type=Path,
        # A folder per download date, as for the EIA files, so a training run can name exactly
        # the data it used.
        default=RAW_DIR / SOURCE / date.today().isoformat(),
        help="where the files go, relative to the folder the command is run from",
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    saved = download_weather(current_region(), args.start, args.end, args.snapshot_dir)
    logger.info("%d new files in %s", len(saved), args.snapshot_dir)


if __name__ == "__main__":
    main()
