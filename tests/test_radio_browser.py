"""Radio Browser adapter contract tests; network is covered by live audit separately."""
from krai_player.core.radio_browser import RadioBrowserProvider, RadioBrowserError


def test_radio_browser_builds_station_metadata_and_accepts_http_streams(monkeypatch):
    provider = RadioBrowserProvider()
    seen = {}

    def fake_request(path, params=None):
        seen["path"] = path
        seen["params"] = params
        return [{
            "stationuuid": "station-1", "name": "Test FM",
            "url": "http://stream.example/radio", "url_resolved": "http://cdn.example/live",
            "homepage": "https://radio.example", "favicon": "https://radio.example/icon.png",
            "country": "Norway", "countrycode": "NO", "language": "norwegian",
            "tags": "jazz,soul", "codec": "MP3", "bitrate": "128",
            "votes": "20", "lastcheckok": 1,
        }]

    monkeypatch.setattr(provider, "_request", fake_request)
    stations = provider.search_stations(name="jazz", country="Norway", language="norwegian", tag="soul")
    assert len(stations) == 1
    station = stations[0]
    assert station.stream_url == "http://cdn.example/live"
    assert station.as_dict()["playback_status"] == "stream_url_resolved"
    assert seen["path"] == "stations/search"
    assert seen["params"]["hidebroken"] == "true"
    assert seen["params"]["name"] == "jazz"


def test_radio_browser_rejects_broken_or_unsafe_station_entries(monkeypatch):
    provider = RadioBrowserProvider()
    monkeypatch.setattr(provider, "_request", lambda *a, **k: [
        {"stationuuid": "broken", "name": "Broken", "url": "https://x.test", "lastcheckok": 0},
        {"stationuuid": "scheme", "name": "Unsafe", "url": "javascript:alert(1)", "lastcheckok": 1},
        {"stationuuid": "missing", "name": "No status", "url": "https://x.test"},
        {"stationuuid": "ok", "name": "OK", "url": "https://x.test", "lastcheckok": 1},
        {"stationuuid": "ok", "name": "Duplicate", "url": "https://y.test", "lastcheckok": 1},
    ])
    stations = provider.search_stations()
    assert [station.station_uuid for station in stations] == ["ok"]


def test_radio_browser_limits_results_and_normalizes_invalid_numeric_metadata(monkeypatch):
    provider = RadioBrowserProvider()
    seen = {}
    monkeypatch.setattr(provider, "_request", lambda path, params=None: seen.update(params=params) or [
        {"stationuuid": "x", "name": "X", "url": "https://x.test", "lastcheckok": 1, "bitrate": "bad", "votes": None}
    ])
    station = provider.search_stations(limit=1000)[0]
    assert seen["params"]["limit"] == 100
    assert station.bitrate == 0
    assert station.votes == 0


def test_radio_browser_surfaces_api_failures(monkeypatch):
    provider = RadioBrowserProvider()
    def fail(*args, **kwargs):
        raise RadioBrowserError("offline")
    monkeypatch.setattr(provider, "_request", fail)
    try:
        provider.check_connection()
    except RadioBrowserError as exc:
        assert "offline" in str(exc)
    else:
        raise AssertionError("expected RadioBrowserError")


def test_radio_browser_click_counter_uses_station_uuid_endpoint(monkeypatch):
    provider = RadioBrowserProvider()
    seen = {}
    expected = "00000000-0000-4000-8000-000000000001"

    def fake_request(path, params=None):
        seen["path"] = path
        return {"ok": True}

    monkeypatch.setattr(provider, "_request", fake_request)
    assert provider.record_station_click(expected) == {"ok": True}
    assert seen["path"] == f"url/{expected}"


def test_radio_browser_click_counter_rejects_invalid_uuid():
    provider = RadioBrowserProvider()
    try:
        provider.record_station_click("../../stations/search")
    except ValueError:
        pass
    else:
        raise AssertionError("invalid station UUID must be rejected")



def test_radio_browser_search_supports_state_city_region_filter():
    provider = RadioBrowserProvider()
    captured = {}

    def fake_request(path, params=None):
        captured.update(params or {})
        return []

    provider._request = fake_request
    provider.search_stations(state="California", limit=7)

    assert captured["state"] == "California"
    assert captured["limit"] == 7


def test_radio_station_state_is_preserved_in_result():
    item = {
        "stationuuid": "00000000-0000-4000-8000-000000000123",
        "name": "City Jazz",
        "url_resolved": "https://radio.example/live",
        "lastcheckok": 1,
        "state": "San Francisco",
        "country": "United States",
    }

    station = RadioBrowserProvider._station(item)
    assert station is not None
    assert station.state == "San Francisco"
    assert station.as_dict()["state"] == "San Francisco"
