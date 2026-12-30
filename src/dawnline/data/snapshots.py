"""Raw downloads are kept in one folder per download date, such as data/raw/eia930/2026-12-30."""

from pathlib import Path

RAW_DIR = Path("data/raw")


def latest_snapshot(source: str) -> Path:
    """The newest dated folder of a source under data/raw, relative to the working directory."""
    source_dir = RAW_DIR / source
    # ISO dates sort by name in date order.
    snapshots = sorted(path for path in source_dir.glob("*") if path.is_dir())
    if not snapshots:
        raise FileNotFoundError(f"No download found in {source_dir}. Run from the repo root.")
    return snapshots[-1]
