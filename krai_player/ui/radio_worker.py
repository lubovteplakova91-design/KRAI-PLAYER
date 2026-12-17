"""Background Radio Browser search worker."""
from PySide6.QtCore import QThread, Signal


class RadioSearchWorker(QThread):
    results_ready = Signal(list, str)

    def __init__(self, provider, name="", country="", language="", tag="", parent=None, state=""):
        super().__init__(parent)
        self.provider = provider
        self.name = str(name or "")
        self.country = str(country or "")
        self.language = str(language or "")
        self.tag = str(tag or "")
        self.state = str(state or "")

    def run(self):
        try:
            results = self.provider.search_stations(
                name=self.name, country=self.country, language=self.language,
                tag=self.tag, limit=100, state=self.state,
            )
            self.results_ready.emit([station.as_dict() for station in results], "")
        except Exception as exc:
            self.results_ready.emit([], str(exc))


class RadioClickWorker(QThread):
    """Send a station click counter update without blocking the playback UI."""

    completed = Signal(str, bool, str)

    def __init__(self, provider, station_uuid: str, parent=None):
        super().__init__(parent)
        self.provider = provider
        self.station_uuid = str(station_uuid or "").strip()

    def run(self):
        try:
            self.provider.record_station_click(self.station_uuid)
            self.completed.emit(self.station_uuid, True, "")
        except Exception as exc:
            self.completed.emit(self.station_uuid, False, str(exc))
