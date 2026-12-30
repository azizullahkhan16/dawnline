"""Settings that change between runs, read from environment variables."""

import os
from dataclasses import dataclass

REGION_ENV_VAR = "DAWNLINE_REGION"

# Chosen from five candidates in notebooks/01_explore_eia.ipynb; reasons in docs/PLAN.md section 5.
DEFAULT_REGION_CODE = "ISNE"


@dataclass(frozen=True)
class Region:
    """A grid region: `code` is EIA's balancing authority code, `time_zone` an IANA name."""

    code: str
    name: str
    time_zone: str


# A region is added here only after its data has been through notebooks/01_explore_eia.ipynb:
# each one has its own gaps, repairs and operator forecast quality.
REGIONS = {
    region.code: region
    for region in [
        # Time zone checked against the EIA files: their local-time column equals the UTC column
        # converted to America/New_York for every ISNE row from 2024 to 2026.
        Region(code="ISNE", name="ISO New England", time_zone="America/New_York"),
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
