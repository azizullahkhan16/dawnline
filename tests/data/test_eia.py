from datetime import date

import pandas as pd
import pytest

from dawnline.config import Region
from dawnline.data.eia import download_demand, half_year_file_names, load_demand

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
    # Whole numbers with no empty hour, which pandas would read as integers.
    assert demand["forecast_mw"].dtype == "float64"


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


class FakeEia:
    def __init__(self, body=b'"Balancing Authority","Data Date"\nTEST,07/01/2024\n'):
        self.body = body
        self.urls = []

    def __call__(self, url):
        self.urls.append(url)
        return self.body


def test_file_names_cover_every_half_year_the_days_touch():
    assert half_year_file_names(date(2024, 6, 30), date(2025, 7, 1)) == [
        "EIA930_BALANCE_2024_Jan_Jun.csv",
        "EIA930_BALANCE_2024_Jul_Dec.csv",
        "EIA930_BALANCE_2025_Jan_Jun.csv",
        "EIA930_BALANCE_2025_Jul_Dec.csv",
    ]
    assert half_year_file_names(date(2024, 7, 1), date(2024, 12, 31)) == [
        "EIA930_BALANCE_2024_Jul_Dec.csv"
    ]


def test_download_saves_each_file_and_a_second_run_fetches_only_what_is_missing(tmp_path):
    eia = FakeEia()
    first_run = download_demand(date(2024, 1, 1), date(2024, 12, 31), tmp_path, eia)
    (tmp_path / "EIA930_BALANCE_2024_Jul_Dec.csv").unlink()

    second_run = download_demand(date(2024, 1, 1), date(2024, 12, 31), tmp_path, eia)

    assert [path.name for path in first_run] == [
        "EIA930_BALANCE_2024_Jan_Jun.csv",
        "EIA930_BALANCE_2024_Jul_Dec.csv",
    ]
    assert first_run[0].read_bytes() == eia.body
    assert [path.name for path in second_run] == ["EIA930_BALANCE_2024_Jul_Dec.csv"]
    assert len(eia.urls) == 3
    assert eia.urls[0].endswith("/sixMonthFiles/EIA930_BALANCE_2024_Jan_Jun.csv")


def test_a_web_page_sent_in_place_of_a_file_is_rejected_and_not_saved(tmp_path):
    not_published = FakeEia(body=b"<!DOCTYPE html><html><head><title>EIA</title>")

    with pytest.raises(RuntimeError, match="2027_Jan_Jun.*not have published"):
        download_demand(date(2027, 1, 1), date(2027, 1, 2), tmp_path, not_published)

    assert not list(tmp_path.iterdir())


def test_start_after_end_is_rejected(tmp_path):
    with pytest.raises(ValueError, match="after end"):
        download_demand(date(2025, 3, 2), date(2025, 3, 1), tmp_path, FakeEia())
