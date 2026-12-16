"""Background online search worker; provider adapters stay off the Qt UI thread."""
from concurrent.futures import ThreadPoolExecutor, as_completed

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
        if not selected or self.isInterruptionRequested():
            self.results_ready.emit(results, errors)
            return

        # Providers are independent HTTP APIs. Query them concurrently so a
        # slow or unavailable service cannot serialize the user's wait across
        # every configured source. Collect in provider order for stable UI rows.
        completed = {}
        with ThreadPoolExecutor(
            max_workers=min(4, len(selected)),
            thread_name_prefix="krai-online-search",
        ) as pool:
            futures = {
                pool.submit(provider.search, self.query, limit=10): (index, name)
                for index, (name, provider) in enumerate(selected)
            }
            for future in as_completed(futures):
                index, name = futures[future]
                try:
                    completed[index] = (future.result(), None)
                except Exception as exc:
                    completed[index] = ([], f"{name}: {exc}")

        for index in range(len(selected)):
            if self.isInterruptionRequested():
                break
            provider_results, error = completed.get(index, ([], None))
            results.extend(provider_results)
            if error:
                errors.append(error)
        self.results_ready.emit(results, errors)
