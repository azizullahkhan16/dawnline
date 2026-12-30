"""Read the EIA-930 bulk files: hourly demand and the operator's forecast for one region."""

from pathlib import Path

import pandas as pd

from dawnline.config import Region

SOURCE = "eia930"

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
EIA_TIME_FORMAT = "%m/%d/%Y %I:%M:%S %p"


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
    return demand.sort_values("utc_end", ignore_index=True)
