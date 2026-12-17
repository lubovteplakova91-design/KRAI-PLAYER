"""Radio Browser directory adapter for KRAI PLAYER.

The directory supplies station metadata and public stream URLs. It does not
certify the copyright status of a station's broadcast; the UI therefore labels
these as directory-listed radio streams and does not claim an open music licence.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any
import uuid
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError


class RadioBrowserError(RuntimeError):
    """Raised when the Radio Browser directory cannot be queried."""


def _http_url(value: Any) -> bool:
    value = str(value or "").strip()
    return value.startswith(("http://", "https://"))


@dataclass(frozen=True)
class RadioStation:
    station_uuid: str
    name: str
    stream_url: str
    homepage: str = ""
    favicon: str = ""
    country: str = ""
    state: str = ""
    country_code: str = ""
    language: str = ""
    tags: str = ""
    codec: str = ""
    bitrate: int = 0
    votes: int = 0
    last_check_ok: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "provider": "Radio Browser",
            "station_uuid": self.station_uuid,
            "track_id": self.station_uuid,
            "title": self.name,
            "artist": self.country or "Интернет-радио",
            "stream_url": self.stream_url,
            "source_url": self.homepage or self.stream_url,
            "artwork_url": self.favicon,
            "country": self.country,
            "state": self.state,
            "country_code": self.country_code,
            "language": self.language,
            "tags": self.tags,
            "codec": self.codec,
            "bitrate": self.bitrate,
            "votes": self.votes,
            "last_check_ok": self.last_check_ok,
            "media_type": "audio",
            "is_online": True,
            "playback_status": "stream_url_resolved",
        }


class RadioBrowserProvider:
    """Search the public Radio Browser directory without credentials."""

    name = "Radio Browser"
    # The Radio Browser API reference documents de1 as a usable mirror; keep
    # the base injectable so the app can adopt DNS-discovered mirrors later.
    API_BASE = "https://de1.api.radio-browser.info"

    def __init__(self, timeout: float = 12.0, api_base: str | None = None):
        self.timeout = max(1.0, float(timeout))
        self.api_base = (api_base or self.API_BASE).rstrip("/")

    def _request(self, path: str, params: dict[str, Any] | None = None) -> Any:
        query = urlencode({key: value for key, value in (params or {}).items() if value not in (None, "")})
        url = f"{self.api_base}/json/{path.lstrip('/')}"
        if query:
            url += "?" + query
        request = Request(url, headers={
            "User-Agent": "KRAI-PLAYER/1.0 (Radio Browser directory client)",
            "Accept": "application/json",
        })
        try:
            with urlopen(request, timeout=self.timeout) as response:
                payload = response.read(4 * 1024 * 1024 + 1)
            if len(payload) > 4 * 1024 * 1024:
                raise RadioBrowserError("Radio Browser response exceeded 4 MiB.")
            import json
            data = json.loads(payload.decode("utf-8"))
        except HTTPError as exc:
            raise RadioBrowserError(f"Radio Browser HTTP {exc.code}.") from exc
        except (URLError, TimeoutError, OSError) as exc:
            raise RadioBrowserError(f"Radio Browser request failed: {exc}") from exc
        except (UnicodeDecodeError, ValueError) as exc:
            raise RadioBrowserError("Radio Browser returned invalid JSON.") from exc
        if isinstance(data, dict) and data.get("error"):
            raise RadioBrowserError(str(data["error"]))
        return data

    @staticmethod
    def _station(item: dict[str, Any]) -> RadioStation | None:
        station_uuid = str(item.get("stationuuid") or "").strip()
        name = str(item.get("name") or "").strip()
        stream_url = str(item.get("url_resolved") or item.get("url") or "").strip()
        # Do not expose directory entries already reported as broken or URLs
        # with non-web schemes. HTTP is retained because many legitimate radio
        # stations have not migrated their public streams to HTTPS.
        if not station_uuid or not name or not _http_url(stream_url):
            return None
        try:
            if int(item.get("lastcheckok") or 0) != 1:
                return None
        except (TypeError, ValueError):
            return None
        try:
            bitrate = max(0, int(item.get("bitrate") or 0))
        except (TypeError, ValueError):
            bitrate = 0
        try:
            votes = max(0, int(item.get("votes") or 0))
        except (TypeError, ValueError):
            votes = 0
        return RadioStation(
            station_uuid=station_uuid,
            name=name,
            stream_url=stream_url,
            homepage=str(item.get("homepage") or "").strip(),
            favicon=str(item.get("favicon") or "").strip(),
            country=str(item.get("country") or "").strip(),
            state=str(item.get("state") or "").strip(),
            country_code=str(item.get("countrycode") or "").strip(),
            language=str(item.get("language") or "").strip(),
            tags=str(item.get("tags") or "").strip(),
            codec=str(item.get("codec") or "").strip(),
            bitrate=bitrate,
            votes=votes,
            last_check_ok=True,
        )

    def record_station_click(self, station_uuid: str) -> Any:
        """Increment Radio Browser's station click counter after playback starts."""
        try:
            normalized_uuid = str(uuid.UUID(str(station_uuid).strip()))
        except (AttributeError, TypeError, ValueError) as exc:
            raise ValueError("Radio Browser station UUID is invalid.") from exc
        return self._request(f"url/{normalized_uuid}")

    def search_stations(
        self, name: str = "", country: str = "", language: str = "",
        tag: str = "", limit: int = 50, state: str = "",
    ) -> list[RadioStation]:
        limit = max(1, min(100, int(limit)))
        params = {
            "name": str(name or "").strip(),
            "country": str(country or "").strip(),
            "language": str(language or "").strip(),
            "tag": str(tag or "").strip(),
            "state": str(state or "").strip(),
            "hidebroken": "true",
            "order": "clickcount",
            "reverse": "true",
            "limit": limit,
        }
        payload = self._request("stations/search", params)
        if not isinstance(payload, list):
            raise RadioBrowserError("Radio Browser returned an unexpected station list.")
        stations = []
        seen = set()
        for item in payload:
            if not isinstance(item, dict):
                continue
            station = self._station(item)
            if station is None or station.station_uuid in seen:
                continue
            seen.add(station.station_uuid)
            stations.append(station)
        return stations

    def search(self, query: str, limit: int = 50) -> list[RadioStation]:
        """Compatibility alias for worker-style provider search."""
        return self.search_stations(name=query, limit=limit)

    def top_stations(self, limit: int = 50) -> list[RadioStation]:
        return self.search_stations(limit=limit)

    def countries(self) -> list[dict[str, Any]]:
        payload = self._request("countries", {"order": "stationcount", "reverse": "true"})
        return payload if isinstance(payload, list) else []

    def languages(self) -> list[dict[str, Any]]:
        payload = self._request("languages", {"order": "stationcount", "reverse": "true"})
        return payload if isinstance(payload, list) else []

    def tags(self) -> list[dict[str, Any]]:
        payload = self._request("tags", {"order": "stationcount", "reverse": "true", "limit": 200})
        return payload if isinstance(payload, list) else []

    def check_connection(self) -> int:
        payload = self._request("stations/search", {"limit": 1, "hidebroken": "true"})
        if not isinstance(payload, list):
            raise RadioBrowserError("Radio Browser health check returned an invalid response.")
        return len(payload)
