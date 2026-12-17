"""Background online search worker; provider adapters stay off the Qt UI thread."""
from queue import Empty, Queue
from threading import Thread
from time import monotonic

from PySide6.QtCore import QThread, Signal


class OnlineSearchWorker(QThread):
    results_ready = Signal(list, list)

    def __init__(
        self, providers: dict, provider_key: str, query: str, parent=None,
        timeout_seconds: float = 25.0,
        limit: int = 50,
    ):
        super().__init__(parent)
        self.providers = providers
        self.provider_key = provider_key
        self.query = str(query or "").strip()
        self.timeout_seconds = max(0.1, float(timeout_seconds))
        self.limit = max(1, min(200, int(limit)))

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
        if not selected or self.isInterruptionRequested():
            self.results_ready.emit(results, errors)
            return

        # Use daemon workers: a provider may issue several sequential HTTP calls,
        # so even socket-level timeouts can outlive the UI's total search deadline.
        # Daemon threads keep such abandoned requests from holding app shutdown.
        completed = Queue()

        def search_provider(index, name, provider):
            try:
                completed.put((index, provider.search(self.query, limit=self.limit), None))
            except Exception as exc:
                completed.put((index, [], f"{name}: {exc}"))

        for index, (name, provider) in enumerate(selected):
            Thread(
                target=search_provider,
                args=(index, name, provider),
                name=f"krai-online-{index}",
                daemon=True,
            ).start()

        deadline = monotonic() + self.timeout_seconds
        received = {}
        while len(received) < len(selected) and not self.isInterruptionRequested():
            remaining = deadline - monotonic()
            if remaining <= 0:
                break
            try:
                index, provider_results, error = completed.get(
                    timeout=min(0.1, remaining)
                )
                received[index] = (provider_results, error)
            except Empty:
                continue

        for index, (name, _provider) in enumerate(selected):
            if index in received:
                provider_results, error = received[index]
                results.extend(provider_results)
                if error:
                    errors.append(error)
            elif self.isInterruptionRequested():
                errors.append(f"{name}: поиск прерван")
            else:
                errors.append(
                    f"{name}: поиск превысил лимит {self.timeout_seconds:g} с"
                )

        self.results_ready.emit(results, errors)
