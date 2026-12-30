from zoneinfo import ZoneInfo

import pytest

from dawnline.config import REGION_ENV_VAR, REGIONS, Region, current_region


def test_region_defaults_to_isne(monkeypatch):
    monkeypatch.delenv(REGION_ENV_VAR, raising=False)
    assert current_region().code == "ISNE"


def test_region_is_read_from_the_environment(monkeypatch):
    second_region = Region(code="TEST", name="Test region", time_zone="UTC")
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
