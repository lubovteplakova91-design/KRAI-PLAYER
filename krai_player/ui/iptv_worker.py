"""Cancelable background IPTV playlist and EPG loading."""
from __future__ import annotations

import threading

from PySide6.QtCore import QThread, Signal

from ..core.iptv import (
    load_m3u_url,
    load_m3u_file,
    load_xmltv_url,
    load_xmltv_file,
    load_russian_catalog,
    IPTVCancelled,
)


class IPTVImportWorker(QThread):
    completed = Signal(str, object, str)

    def __init__(self, kind: str, url: str, parent=None):
        super().__init__(parent)
        self.kind = str(kind)
        self.url = str(url)
        self._cancel_event = threading.Event()
        self._response_lock = threading.Lock()
        self._active_response = None

    def _set_active_response(self, response):
        with self._response_lock:
            self._active_response = response

    def cancel(self):
        """Cancel cooperatively and close an in-flight HTTP response immediately."""
        self._cancel_event.set()
        self.requestInterruption()
        with self._response_lock:
            response = self._active_response
        if response is not None:
            try:
                response.close()
            except Exception:
                pass

    def _cancelled(self) -> bool:
        return self._cancel_event.is_set() or self.isInterruptionRequested()

    def run(self):
        try:
            if self._cancelled():
                return
            options = {
                "cancel_event": self._cancel_event,
                "response_callback": self._set_active_response,
            }
            if self.kind == "playlist":
                result = load_m3u_url(self.url, timeout=6.0, **options)
            elif self.kind == "local_playlist":
                result = load_m3u_file(self.url, cancel_event=self._cancel_event)
            elif self.kind == "russian_catalog":
                result = load_russian_catalog(timeout=6.0, **options)
            elif self.kind == "epg":
                result = load_xmltv_url(self.url, timeout=6.0, **options)
            elif self.kind == "epg_file":
                result = load_xmltv_file(self.url, cancel_event=self._cancel_event)
            else:
                raise ValueError("Неизвестный тип IPTV-источника.")
            if not self._cancelled():
                self.completed.emit(self.kind, result, "")
        except IPTVCancelled:
            # Expected cancellation; do not surface it as an error or commit
            # partially downloaded data to the library.
            return
        except Exception as exc:
            if not self._cancelled():
                self.completed.emit(self.kind, None, str(exc))
        finally:
            self._set_active_response(None)
