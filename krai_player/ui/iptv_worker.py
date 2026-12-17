"""Background IPTV playlist and EPG loading."""
from PySide6.QtCore import QThread, Signal
from ..core.iptv import load_m3u_url, load_m3u_file, load_xmltv_url, load_xmltv_file, load_russian_catalog


class IPTVImportWorker(QThread):
    completed = Signal(str, object, str)

    def __init__(self, kind: str, url: str, parent=None):
        super().__init__(parent)
        self.kind = str(kind)
        self.url = str(url)
        self._cancelled = False

    def cancel(self):
        self._cancelled = True
        self.requestInterruption()

    def run(self):
        try:
            if self.isInterruptionRequested():
                return
            if self.kind == "playlist":
                result = load_m3u_url(self.url)
            elif self.kind == "local_playlist":
                result = load_m3u_file(self.url)
            elif self.kind == "russian_catalog":
                result = load_russian_catalog()
            elif self.kind == "epg":
                result = load_xmltv_url(self.url)
            elif self.kind == "epg_file":
                result = load_xmltv_file(self.url)
            else:
                raise ValueError("Неизвестный тип IPTV-источника.")
            if not self.isInterruptionRequested():
                self.completed.emit(self.kind, result, "")
        except Exception as exc:
            if not self.isInterruptionRequested():
                self.completed.emit(self.kind, None, str(exc))
