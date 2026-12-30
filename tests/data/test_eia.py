import pandas as pd
import pytest

from dawnline.config import Region
from dawnline.data.eia import load_demand

REGION = Region(
    code="TEST",
    name="Test region",
    time_zone="America/New_York",
    plausible_demand_mw=(1_000, 5_000),
    weather_stations=(),
)
HEADER = (
    '"Balancing Authority","Data Date","Local Time at End of Hour","UTC Time at End of Hour",'
    '"Demand Forecast (MW)","Demand (MW)","Demand (MW) (Imputed)"'
)


def write_eia_file(folder, name, rows):
    (folder / name).write_text("\n".join([HEADER, *rows]) + "\n")


def test_load_demand_keeps_one_regions_hours_in_time_order(tmp_path):
    write_eia_file(
        tmp_path,
        "EIA930_BALANCE_2024_Jul_Dec.csv",
        ["TEST,07/01/2024,07/01/2024 1:00:00 AM,07/01/2024 5:00:00 AM,2100,2000,"],
    )
    write_eia_file(
        tmp_path,
        "EIA930_BALANCE_2024_Jan_Jun.csv",
        [
            "ELSE,06/30/2024,06/30/2024 11:00:00 PM,07/01/2024 4:00:00 AM,900,800,",
            "TEST,06/30/2024,06/30/2024 12:00:00 AM,06/30/2024 4:00:00 AM,2300,,2300",
            "TEST,06/30/2024,06/30/2024 11:00:00 PM,07/01/2024 3:00:00 AM,2200,2150,",
        ],
    )

    demand = load_demand(tmp_path, REGION)

    assert list(demand.columns) == ["region", "utc_end", "local_end", "demand_mw", "forecast_mw"]
    assert set(demand["region"]) == {"TEST"}
    assert demand["utc_end"].tolist() == [
        pd.Timestamp("2024-06-30 04:00", tz="UTC"),
        pd.Timestamp("2024-07-01 03:00", tz="UTC"),
        pd.Timestamp("2024-07-01 05:00", tz="UTC"),
    ]
    assert demand["local_end"].iloc[0] == pd.Timestamp("2024-06-30 00:00")
    assert demand["forecast_mw"].tolist() == [2300.0, 2200.0, 2100.0]


def test_an_hour_eia_repaired_stays_empty(tmp_path):
    write_eia_file(
        tmp_path,
        "EIA930_BALANCE_2024_Jan_Jun.csv",
        ["TEST,06/30/2024,06/30/2024 12:00:00 AM,06/30/2024 4:00:00 AM,2300,,2300"],
    )

    assert load_demand(tmp_path, REGION)["demand_mw"].isna().all()


def test_a_folder_without_eia_files_is_reported(tmp_path):
    with pytest.raises(FileNotFoundError, match="EIA930_BALANCE"):
        load_demand(tmp_path, REGION)
