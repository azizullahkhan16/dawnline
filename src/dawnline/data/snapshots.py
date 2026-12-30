"""Raw downloads are kept in one folder per download date, such as data/raw/eia930/2026-12-30."""

import urllib.error
import urllib.request
from pathlib import Path

RAW_DIR = Path("data/raw")
REQUEST_TIMEOUT_SECONDS = 120


def latest_snapshot(source: str) -> Path:
    """The newest dated folder of a source under data/raw, relative to the working directory."""
    source_dir = RAW_DIR / source
    # ISO dates sort by name in date order.
    snapshots = sorted(path for path in source_dir.glob("*") if path.is_dir())
    if not snapshots:
        raise FileNotFoundError(
            f"No download found in {source_dir}. Download the data first (README, 'Get the data "
            "and build the model inputs') and run this from the repository's root folder."
        )
    return snapshots[-1]


def http_get(url: str) -> bytes:
    """The body of a GET request; raises RuntimeError saying why if the request fails."""
    try:
        with urllib.request.urlopen(url, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            return response.read()
    except urllib.error.HTTPError as error:
        reason = error.read().decode(errors="replace")
        raise RuntimeError(f"HTTP {error.code} from {url}: {reason}") from error
    except urllib.error.URLError as error:
        raise RuntimeError(f"Could not reach {url}: {error.reason}") from error


def save_download(path: Path, body: bytes) -> None:
    """Write a downloaded file, creating its folder; the file appears only once it is complete."""
    path.parent.mkdir(parents=True, exist_ok=True)
    # Written under another name first: downloads skip files that exist, so a file cut short
    # by a crash would otherwise be taken as done on the next run.
    partial = path.with_suffix(".partial")
    partial.write_bytes(body)
    partial.replace(path)
