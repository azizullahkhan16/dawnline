import io
import urllib.error

import pytest

from dawnline.data import snapshots
from dawnline.data.snapshots import http_get, latest_snapshot, save_download


def test_latest_snapshot_is_the_newest_date(tmp_path, monkeypatch):
    for day in ("2026-12-30", "2027-01-02", "2026-02-15"):
        (tmp_path / "data" / "raw" / "eia930" / day).mkdir(parents=True)
    monkeypatch.chdir(tmp_path)

    assert latest_snapshot("eia930").name == "2027-01-02"


def test_a_source_with_no_download_is_reported(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    with pytest.raises(FileNotFoundError, match="eia930"):
        latest_snapshot("eia930")


def test_http_error_carries_the_servers_reason(monkeypatch):
    def refuse(url, timeout):
        body = io.BytesIO(b'{"error":true,"reason":"Invalid value"}')
        raise urllib.error.HTTPError(url, 400, "Bad Request", {}, body)

    monkeypatch.setattr(snapshots.urllib.request, "urlopen", refuse)

    with pytest.raises(RuntimeError, match="HTTP 400.*Invalid value"):
        http_get("https://example.invalid/v1/forecast")


def test_a_server_that_cannot_be_reached_is_reported(monkeypatch):
    def unreachable(url, timeout):
        raise urllib.error.URLError("no route to host")

    monkeypatch.setattr(snapshots.urllib.request, "urlopen", unreachable)

    with pytest.raises(RuntimeError, match="Could not reach.*no route to host"):
        http_get("https://example.invalid/file.csv")


def test_a_download_is_saved_whole_in_a_new_folder(tmp_path):
    path = tmp_path / "new" / "folder" / "file.csv"

    save_download(path, b"all of it")

    assert path.read_bytes() == b"all of it"
    assert [saved.name for saved in path.parent.iterdir()] == ["file.csv"]
