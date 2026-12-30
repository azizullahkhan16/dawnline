from zoneinfo import ZoneInfo

import pytest

from dawnline.config import REGION_ENV_VAR, REGIONS, Region, current_region


def test_region_defaults_to_isne(monkeypatch):
    monkeypatch.delenv(REGION_ENV_VAR, raising=False)
    assert current_region().code == "ISNE"


def test_region_is_read_from_the_environment(monkeypatch):
    second_region = Region(
        code="TEST",
        name="Test region",
        time_zone="UTC",
        plausible_demand_mw=(1_000, 5_000),
        weather_stations=(),
    )
    monkeypatch.setitem(REGIONS, "TEST", second_region)
    monkeypatch.setenv(REGION_ENV_VAR, "TEST")
    assert current_region() is second_region


def test_unknown_region_is_rejected_with_the_known_ones_listed(monkeypatch):
    monkeypatch.setenv(REGION_ENV_VAR, "NOPE")
    with pytest.raises(ValueError, match="NOPE.*ISNE"):
        current_region()


@pytest.mark.parametrize("region", REGIONS.values(), ids=lambda region: region.code)
def test_region_time_zone_exists(region):
    ZoneInfo(region.time_zone)


@pytest.mark.parametrize("region", REGIONS.values(), ids=lambda region: region.code)
def test_region_weather_stations_are_distinct_places_on_the_map(region):
    stations = region.weather_stations

    assert stations
    assert len({station.code for station in stations}) == len(stations)
    assert all(-90 <= station.latitude <= 90 for station in stations)
    assert all(-180 <= station.longitude <= 180 for station in stations)


@pytest.mark.parametrize("region", REGIONS.values(), ids=lambda region: region.code)
def test_region_plausible_demand_is_a_positive_range(region):
    lowest, highest = region.plausible_demand_mw

    assert 0 < lowest < highest
