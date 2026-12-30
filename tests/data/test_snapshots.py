import pytest

from dawnline.data.snapshots import latest_snapshot


def test_latest_snapshot_is_the_newest_date(tmp_path, monkeypatch):
    for day in ("2026-12-30", "2027-01-02", "2026-02-15"):
        (tmp_path / "data" / "raw" / "eia930" / day).mkdir(parents=True)
    monkeypatch.chdir(tmp_path)

    assert latest_snapshot("eia930").name == "2027-01-02"


def test_a_source_with_no_download_is_reported(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    with pytest.raises(FileNotFoundError, match="eia930"):
        latest_snapshot("eia930")
