"""Download and read the EIA-930 bulk files: hourly demand and the operator's forecast."""

import argparse
import logging
from collections.abc import Callable
from datetime import date
from pathlib import Path

import pandas as pd

from dawnline.config import Region
from dawnline.data.snapshots import RAW_DIR, http_get, save_download

logger = logging.getLogger(__name__)

SOURCE = "eia930"

# EIA's "six-month files": one CSV per half year, holding every region, with no account needed.
# The other way in, EIA's API, needs a key that EIA sends to a registered email address.
BULK_FILES_URL = "https://www.eia.gov/electricity/gridmonitor/sixMonthFiles"

# The files have 44 columns, most of them generation by fuel. EIA's repaired demand columns are
# left out on purpose: for ISNE every repaired value equals the operator's forecast
# (notebooks/01_explore_eia.ipynb, section 2), which would leak the benchmark into the target.
COLUMNS = {
    "Balancing Authority": "region",
    "UTC Time at End of Hour": "utc_end",
    "Local Time at End of Hour": "local_end",
    "Demand (MW)": "demand_mw",
    "Demand Forecast (MW)": "forecast_mw",
}
FIRST_COLUMN = b"Balancing Authority"
EIA_TIME_FORMAT = "%m/%d/%Y %I:%M:%S %p"


def half_year_file_names(start: date, end: date) -> list[str]:
    """Names of the six-month files that hold the days from start to end, oldest first."""
    names = []
    for year in range(start.year, end.year + 1):
        if start <= date(year, 6, 30) and end >= date(year, 1, 1):
            names.append(f"EIA930_BALANCE_{year}_Jan_Jun.csv")
        if start <= date(year, 12, 31) and end >= date(year, 7, 1):
            names.append(f"EIA930_BALANCE_{year}_Jul_Dec.csv")
    return names


def download_demand(
    start: date, end: date, snapshot_dir: Path, fetch: Callable[[str], bytes] = http_get
) -> list[Path]:
    """Save the six-month files holding start to end under snapshot_dir; returns the new files."""
    if start > end:
        raise ValueError(f"start {start} is after end {end}")
    saved = []
    for name in half_year_file_names(start, end):
        path = snapshot_dir / name
        if path.exists():
            logger.info("kept  %s", path)
            continue
        body = fetch(f"{BULK_FILES_URL}/{name}")
        # EIA answers a request for a file it does not have with a web page and status 200, not
        # an error (seen on 30 December 2026 for a half year that had not started).
        if FIRST_COLUMN not in body[:100]:
            raise RuntimeError(
                f"{name} did not come back as an EIA data file. EIA may not have published "
                "that half year yet; try an earlier --end."
            )
        save_download(path, body)
        logger.info("saved %s", path)
        saved.append(path)
    return saved


def load_demand(snapshot_dir: Path, region: Region) -> pd.DataFrame:
    """One row per hour, oldest first; `utc_end` (UTC) and `local_end` end the hour; MW values."""
    files = sorted(snapshot_dir.glob("EIA930_BALANCE_*.csv"))
    if not files:
        raise FileNotFoundError(f"No EIA930_BALANCE_*.csv files in {snapshot_dir}")
    all_regions = (pd.read_csv(file, usecols=list(COLUMNS)) for file in files)
    demand = pd.concat(
        frame[frame["Balancing Authority"] == region.code] for frame in all_regions
    ).rename(columns=COLUMNS)[list(COLUMNS.values())]
    demand["utc_end"] = pd.to_datetime(demand["utc_end"], format=EIA_TIME_FORMAT, utc=True)
    demand["local_end"] = pd.to_datetime(demand["local_end"], format=EIA_TIME_FORMAT)
    # The files hold whole numbers, so without this a column's type would depend on whether the
    # region happens to have an empty hour.
    megawatts = ["demand_mw", "forecast_mw"]
    demand[megawatts] = demand[megawatts].astype("float64")
    return demand.sort_values("utc_end", ignore_index=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", type=date.fromisoformat, required=True, help="first day")
    parser.add_argument("--end", type=date.fromisoformat, required=True, help="last day")
    parser.add_argument(
        "--snapshot-dir",
        type=Path,
        # A folder per download date, so a training run can name exactly the data it used. A
        # file's name does not fix its contents: on 30 December 2026 even the 2024 files had
        # been modified the day before.
        default=RAW_DIR / SOURCE / date.today().isoformat(),
        help="where the files go, relative to the folder the command is run from",
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        saved = download_demand(args.start, args.end, args.snapshot_dir)
    except RuntimeError as error:
        # A refused or unreachable download is for the reader to act on, so no traceback.
        raise SystemExit(f"error: {error}") from None
    logger.info("%d new files in %s", len(saved), args.snapshot_dir)


if __name__ == "__main__":
    main()
