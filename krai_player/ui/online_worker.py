"""Background online search worker; provider adapters stay off the Qt UI thread."""
from concurrent.futures import ThreadPoolExecutor, wait

from PySide6.QtCore import QThread, Signal


class OnlineSearchWorker(QThread):
    results_ready = Signal(list, list)

    def __init__(
        self, providers: dict, provider_key: str, query: str, parent=None,
        timeout_seconds: float = 25.0,
    ):
        super().__init__(parent)
        self.providers = providers
        self.provider_key = provider_key
        self.query = str(query or "").strip()
        self.timeout_seconds = max(0.1, float(timeout_seconds))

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

        # A provider may perform several HTTP requests (e.g. IA metadata lookups).
        # Bound the total wait per search instead of relying only on each request's
        # socket timeout. Never wait for timed-out futures during executor shutdown.
        pool = ThreadPoolExecutor(
            max_workers=min(4, len(selected)),
            thread_name_prefix="krai-online-search",
        )
        futures = {
            pool.submit(provider.search, self.query, limit=10): (index, name)
            for index, (name, provider) in enumerate(selected)
        }
        try:
            done, pending = wait(futures, timeout=self.timeout_seconds)
            completed = {}
            for future in done:
                index, name = futures[future]
                try:
                    completed[index] = (future.result(), None)
                except Exception as exc:
                    completed[index] = ([], f"{name}: {exc}")
            for future in pending:
                index, name = futures[future]
                completed[index] = ([], f"{name}: поиск превысил лимит {self.timeout_seconds:g} с")
                future.cancel()

            for index in range(len(selected)):
                if self.isInterruptionRequested():
                    break
                provider_results, error = completed.get(index, ([], None))
                results.extend(provider_results)
                if error:
                    errors.append(error)
            self.results_ready.emit(results, errors)
        finally:
            # Running urllib calls cannot be force-killed safely. They have their
            # own socket timeout; don't block this QThread/UI while they wind down.
            pool.shutdown(wait=False, cancel_futures=True)
