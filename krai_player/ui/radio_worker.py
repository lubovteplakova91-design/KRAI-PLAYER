"""Background Radio Browser search worker."""
from PySide6.QtCore import QThread, Signal


class RadioSearchWorker(QThread):
    results_ready = Signal(list, str)

    def __init__(self, provider, name="", country="", language="", tag="", parent=None):
        super().__init__(parent)
        self.provider = provider
        self.name = str(name or "")
        self.country = str(country or "")
        self.language = str(language or "")
        self.tag = str(tag or "")

    def run(self):
        try:
            results = self.provider.search_stations(
                name=self.name, country=self.country, language=self.language,
                tag=self.tag, limit=100,
            )
            self.results_ready.emit([station.as_dict() for station in results], "")
        except Exception as exc:
            self.results_ready.emit([], str(exc))
