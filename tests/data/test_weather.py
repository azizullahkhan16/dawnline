import io
import urllib.error
from datetime import date
from urllib.parse import parse_qs, urlsplit

import pytest

from dawnline.config import Region, WeatherStation
from dawnline.data import weather
from dawnline.data.weather import (
    ACTUAL,
    FORECAST,
    calendar_year_spans,
    download_weather,
    http_get,
    request_url,
)

STATION_A = WeatherStation("AAA", "Place A", 42.5, -71.25)
STATION_B = WeatherStation("BBB", "Place B", 41.0, -73.0)
TWO_STATION_REGION = Region(
    code="TEST", name="Test region", time_zone="UTC", weather_stations=(STATION_A, STATION_B)
)


class FakeOpenMeteo:
    def __init__(self):
        self.urls = []

    def __call__(self, url):
        self.urls.append(url)
        return f"body of request {len(self.urls)}".encode()


def no_sleep(_seconds):
    pass


def test_spans_split_at_each_new_year():
    assert list(calendar_year_spans(date(2024, 11, 5), date(2026, 2, 3))) == [
        (date(2024, 11, 5), date(2024, 12, 31)),
        (date(2025, 1, 1), date(2025, 12, 31)),
        (date(2026, 1, 1), date(2026, 2, 3)),
    ]


def test_a_single_day_is_one_span():
    assert list(calendar_year_spans(date(2025, 7, 15), date(2025, 7, 15))) == [
        (date(2025, 7, 15), date(2025, 7, 15))
    ]


def test_forecast_url_asks_for_each_variable_at_each_lead():
    url = urlsplit(request_url(FORECAST, STATION_A, date(2025, 1, 1), date(2025, 12, 31)))
    query = parse_qs(url.query)

    assert f"{url.scheme}://{url.netloc}{url.path}" == FORECAST.endpoint
    assert query["latitude"] == ["42.5"]
    assert query["longitude"] == ["-71.25"]
    assert query["start_date"] == ["2025-01-01"]
    assert query["end_date"] == ["2025-12-31"]
    assert query["timezone"] == ["GMT"]
    series = query["hourly"][0].split(",")
    assert "temperature_2m_previous_day1" in series
    assert "temperature_2m_previous_day2" in series
    assert len(series) == len(weather.VARIABLES) * len(weather.FORECAST_LEAD_DAYS)


def test_actual_url_asks_for_the_plain_variables():
    url = urlsplit(request_url(ACTUAL, STATION_A, date(2025, 1, 1), date(2025, 1, 2)))

    assert parse_qs(url.query)["hourly"] == [",".join(weather.VARIABLES)]


def test_download_saves_each_answer_unchanged(tmp_path):
    open_meteo = FakeOpenMeteo()

    saved = download_weather(
        TWO_STATION_REGION, date(2024, 12, 30), date(2025, 1, 2), tmp_path, open_meteo, no_sleep
    )

    # 2 datasets x 2 stations x 2 calendar years
    assert len(saved) == len(open_meteo.urls) == 8
    assert (tmp_path / "forecast" / "AAA_2024-12-30_2024-12-31.json").read_bytes() == (
        b"body of request 1"
    )
    assert (tmp_path / "actual" / "BBB_2025-01-01_2025-01-02.json").exists()
    assert not list(tmp_path.rglob("*.partial"))


def test_second_run_fetches_only_what_is_missing(tmp_path):
    span = (date(2025, 3, 1), date(2025, 3, 2))
    download_weather(TWO_STATION_REGION, *span, tmp_path, FakeOpenMeteo(), no_sleep)
    (tmp_path / "actual" / "BBB_2025-03-01_2025-03-02.json").unlink()
    second_run = FakeOpenMeteo()

    saved = download_weather(TWO_STATION_REGION, *span, tmp_path, second_run, no_sleep)

    assert [path.name for path in saved] == ["BBB_2025-03-01_2025-03-02.json"]
    assert len(second_run.urls) == 1


def test_download_pauses_after_each_request(tmp_path):
    pauses = []

    download_weather(
        TWO_STATION_REGION,
        date(2025, 3, 1),
        date(2025, 3, 1),
        tmp_path,
        FakeOpenMeteo(),
        pauses.append,
    )

    assert pauses == [weather.SECONDS_BETWEEN_REQUESTS] * 4


def test_start_after_end_is_rejected(tmp_path):
    with pytest.raises(ValueError, match="after end"):
        download_weather(
            TWO_STATION_REGION, date(2025, 3, 2), date(2025, 3, 1), tmp_path, FakeOpenMeteo()
        )


def test_http_error_carries_the_servers_reason(monkeypatch):
    def refuse(url, timeout):
        body = io.BytesIO(b'{"error":true,"reason":"Invalid value"}')
        raise urllib.error.HTTPError(url, 400, "Bad Request", {}, body)

    monkeypatch.setattr(weather.urllib.request, "urlopen", refuse)

    with pytest.raises(RuntimeError, match="HTTP 400.*Invalid value"):
        http_get("https://example.invalid/v1/forecast")
