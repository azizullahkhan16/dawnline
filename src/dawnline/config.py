"""Settings that change between runs, read from environment variables."""

import os
from dataclasses import dataclass

REGION_ENV_VAR = "DAWNLINE_REGION"

# Chosen from five candidates in notebooks/01_explore_eia.ipynb; reasons in docs/PLAN.md section 5.
DEFAULT_REGION_CODE = "ISNE"


@dataclass(frozen=True)
class WeatherStation:
    """A place weather is downloaded for; `code` is its airport code and names its files."""

    code: str
    name: str
    latitude: float
    longitude: float


@dataclass(frozen=True)
class Region:
    """A grid region: `code` is EIA's balancing authority code, `time_zone` an IANA name."""

    code: str
    name: str
    time_zone: str
    plausible_demand_mw: tuple[float, float]
    weather_stations: tuple[WeatherStation, ...]


# A region is added here only after its data has been through notebooks/01_explore_eia.ipynb:
# each one has its own gaps, repairs and operator forecast quality.
REGIONS = {
    region.code: region
    for region in [
        Region(
            code="ISNE",
            name="ISO New England",
            # Checked against the EIA files: their local-time column equals the UTC column
            # converted to America/New_York for every ISNE row from 2024 to 2026.
            time_zone="America/New_York",
            # Wider than anything on record, so a value outside it is a bad reading. The EIA
            # files for 2024 to 2026 run from 5,140 MW (forecast) to 25,898 MW, and the all-time
            # peak is 28,130 MW on 2 August 2006 (iso-ne.com/about/key-stats).
            plausible_demand_mw=(3_000, 30_000),
            # The eight stations ISO New England's own load forecast used until it grew to 23
            # in 2023 (ISO-NE, "Long-Term Load Forecast Methodology Overview", 27 September
            # 2019, slide 32). Coordinates are from the US National Weather Service station
            # list, api.weather.gov/stations/K<code>.
            weather_stations=(
                WeatherStation("BOS", "Boston, MA", 42.3606, -71.0106),
                WeatherStation("BDR", "Bridgeport, CT", 41.1642, -73.1266),
                WeatherStation("BTV", "Burlington, VT", 44.4681, -73.1503),
                WeatherStation("CON", "Concord, NH", 43.2049, -71.5026),
                WeatherStation("PWM", "Portland, ME", 43.6422, -70.3044),
                WeatherStation("PVD", "Providence, RI", 41.7223, -71.4277),
                WeatherStation("BDL", "Windsor Locks, CT", 41.9381, -72.6825),
                WeatherStation("ORH", "Worcester, MA", 42.2706, -71.8731),
            ),
        ),
    ]
}


def current_region() -> Region:
    """The region named by DAWNLINE_REGION (ISNE if unset); raises ValueError if it is unknown."""
    code = os.environ.get(REGION_ENV_VAR, DEFAULT_REGION_CODE)
    if code not in REGIONS:
        known = ", ".join(sorted(REGIONS))
        raise ValueError(
            f"{REGION_ENV_VAR}={code!r} is not a known region. Known regions: {known}."
        )
    return REGIONS[code]
