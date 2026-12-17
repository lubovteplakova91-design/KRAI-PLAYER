"""Background online search worker; provider adapters stay off the Qt UI thread."""
from PySide6.QtCore import QThread, Signal


class OnlineSearchWorker(QThread):
    results_ready = Signal(list, list)

    def __init__(self, providers: dict, provider_key: str, query: str, parent=None):
        super().__init__(parent)
        self.providers = providers
        self.provider_key = provider_key
        self.query = str(query or "").strip()

    def run(self):
        results = []
        errors = []
        selected = (
            list(self.providers.items())
            if self.provider_key == "all"
            else [(self.provider_key, self.providers[self.provider_key])]
            if self.provider_key in self.providers
            else []
        )
        for name, provider in selected:
            if self.isInterruptionRequested():
                break
            try:
                results.extend(provider.search(self.query, limit=10))
            except Exception as exc:
                errors.append(f"{name}: {exc}")
        self.results_ready.emit(results, errors)
