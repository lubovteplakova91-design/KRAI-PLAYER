"""Persistent favorites and recently played stations for KRAI PLAYER."""
from __future__ import annotations

import json
from typing import Any


class RadioLibrary:
    """Persist a small, validated station library in the existing app settings DB."""

    FAVORITES_KEY = "radio_favorites_v1"
    HISTORY_KEY = "radio_history_v1"

    def __init__(self, database, max_history: int = 100):
        self.database = database
        self.max_history = max(1, min(500, int(max_history)))

    @staticmethod
    def _station_uuid(station: dict[str, Any]) -> str:
        return str(station.get("station_uuid") or station.get("track_id") or "").strip()

    @classmethod
    def _normalize(cls, station: dict[str, Any]) -> dict[str, Any] | None:
        if not isinstance(station, dict):
            return None
        station_uuid = cls._station_uuid(station)
        stream_url = str(station.get("stream_url") or "").strip()
        if not station_uuid or not stream_url.startswith(("http://", "https://")):
            return None
        keys = (
            "provider", "station_uuid", "track_id", "title", "artist",
            "stream_url", "source_url", "artwork_url", "country",
            "country_code", "language", "tags", "codec", "bitrate",
            "votes", "last_check_ok", "media_type", "is_online",
            "playback_status",
        )
        result = {key: station[key] for key in keys if key in station}
        result["provider"] = "Radio Browser"
        result["station_uuid"] = station_uuid
        result["track_id"] = station_uuid
        result["stream_url"] = stream_url
        result.setdefault("title", "Без названия")
        return result

    def _load(self, key: str) -> list[dict[str, Any]]:
        try:
            payload = json.loads(self.database.get_setting(key, "[]"))
        except (TypeError, ValueError):
            return []
        if not isinstance(payload, list):
            return []
        result = []
        seen = set()
        for item in payload:
            station = self._normalize(item)
            if station is None or station["station_uuid"] in seen:
                continue
            seen.add(station["station_uuid"])
            result.append(station)
        return result

    def _save(self, key: str, stations: list[dict[str, Any]]) -> None:
        self.database.set_setting(
            key,
            json.dumps(stations, ensure_ascii=False, separators=(",", ":")),
        )

    def favorites(self) -> list[dict[str, Any]]:
        return self._load(self.FAVORITES_KEY)

    def history(self) -> list[dict[str, Any]]:
        return self._load(self.HISTORY_KEY)

    def is_favorite(self, station_uuid: str) -> bool:
        target = str(station_uuid or "").strip()
        return bool(target and any(
            item["station_uuid"] == target for item in self.favorites()
        ))

    def toggle_favorite(self, station: dict[str, Any]) -> bool:
        normalized = self._normalize(station)
        if normalized is None:
            raise ValueError("A station UUID and a valid HTTP(S) stream URL are required.")
        favorites = self.favorites()
        station_uuid = normalized["station_uuid"]
        if any(item["station_uuid"] == station_uuid for item in favorites):
            favorites = [item for item in favorites if item["station_uuid"] != station_uuid]
            self._save(self.FAVORITES_KEY, favorites)
            return False
        favorites.insert(0, normalized)
        self._save(self.FAVORITES_KEY, favorites)
        return True

    def remove_favorite(self, station_uuid: str) -> bool:
        target = str(station_uuid or "").strip()
        favorites = self.favorites()
        updated = [item for item in favorites if item["station_uuid"] != target]
        if len(updated) == len(favorites):
            return False
        self._save(self.FAVORITES_KEY, updated)
        return True

    def record_playback(self, station: dict[str, Any]) -> None:
        normalized = self._normalize(station)
        if normalized is None:
            raise ValueError("A station UUID and a valid HTTP(S) stream URL are required.")
        station_uuid = normalized["station_uuid"]
        history = [item for item in self.history() if item["station_uuid"] != station_uuid]
        history.insert(0, normalized)
        self._save(self.HISTORY_KEY, history[: self.max_history])

    def clear_history(self) -> int:
        """Remove all recently played stations and return the number removed."""
        history = self.history()
        if not history:
            return 0
        self._save(self.HISTORY_KEY, [])
        return len(history)
