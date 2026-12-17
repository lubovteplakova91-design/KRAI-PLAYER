"""Asynchronous Last.fm Discovery worker; all results are metadata-only."""
from PySide6.QtCore import QThread, Signal


class DiscoveryWorker(QThread):
    results_ready = Signal(list, str, str)

    def __init__(self, provider, mode: str, values: dict | None = None, parent=None):
        super().__init__(parent)
        self.provider = provider
        self.mode = str(mode)
        self.values = dict(values or {})

    def run(self):
        try:
            limit = max(1, min(50, int(self.values.get("limit", 30))))
            if self.mode == "similar_tracks":
                result = self.provider.similar_tracks(
                    self.values.get("artist", ""), self.values.get("track", ""), limit
                )
                items = [track.as_dict() for track in result]
            elif self.mode == "similar_artists":
                items = self.provider.similar_artists(self.values.get("artist", ""), limit)
            elif self.mode == "top_albums":
                items = self.provider.top_albums(self.values.get("artist", ""), limit)
            elif self.mode == "genre":
                items = [track.as_dict() for track in self.provider.tag_top_tracks(
                    self.values.get("tag", ""), limit
                )]
            elif self.mode == "mood":
                items = [track.as_dict() for track in self.provider.tag_top_tracks(
                    self.values.get("tag", ""), limit
                )]
            elif self.mode == "album_search":
                items = self.provider.album_search(self.values.get("query", ""), limit)
            else:
                raise ValueError(f"Unsupported discovery mode: {self.mode}")
            self.results_ready.emit(items, "", self.mode)
        except Exception as exc:
            self.results_ready.emit([], str(exc), self.mode)
