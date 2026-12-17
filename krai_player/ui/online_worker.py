"""Background online search worker with bounded deadlines, cancellation and TTL cache."""
from queue import Empty, Queue
from threading import BoundedSemaphore, Lock, Thread
from time import monotonic

from PySide6.QtCore import QThread, Signal


_CACHE_TTL_SECONDS = 180.0
_CACHE_MAX_ENTRIES = 256
_SEARCH_CACHE = {}
_SEARCH_CACHE_LOCK = Lock()
_MAX_ACTIVE_PROVIDER_CALLS = 16
_ACTIVE_PROVIDER_CALLS = BoundedSemaphore(_MAX_ACTIVE_PROVIDER_CALLS)


def clear_online_search_cache():
    """Drop all in-memory provider results, e.g. after credentials change."""
    with _SEARCH_CACHE_LOCK:
        _SEARCH_CACHE.clear()


def _provider_search_cached(name, provider, query, limit, filters=None, offset=0):
    normalized_filters = tuple(sorted(
        (str(key), str(value))
        for key, value in (filters or {}).items()
        if value not in (None, "", [], ())
    ))
    key = (
        id(provider), str(name).casefold(), str(query).casefold(),
        int(limit), normalized_filters, max(0, int(offset)),
    )
    now = monotonic()
    with _SEARCH_CACHE_LOCK:
        cached = _SEARCH_CACHE.get(key)
        if cached is not None:
            expires_at, cached_provider, cached_results = cached
            if expires_at > now and cached_provider is provider:
                return list(cached_results), True
            _SEARCH_CACHE.pop(key, None)

    # Cache only successful provider calls. Exceptions are reported to the
    # caller and never turn into a sticky outage for the whole TTL.
    if normalized_filters:
        supported = set(getattr(provider, "search_filter_keys", ()))
        requested = {key for key, _value in normalized_filters}
        if not requested.issubset(supported):
            raise RuntimeError(
                f"Источник не поддерживает выбранные фильтры: "
                f"{', '.join(sorted(requested - supported))}"
            )
    if int(offset) > 0 and not getattr(provider, "supports_pagination", False):
        raise RuntimeError("Источник не поддерживает постраничный поиск.")
    if normalized_filters or int(offset) > 0:
        results = list(provider.search(
            query, limit=limit,
            filters=dict(normalized_filters),
            offset=offset,
        ) or [])
    else:
        # Legacy metadata providers retain their original search contract.
        results = list(provider.search(query, limit=limit) or [])
    with _SEARCH_CACHE_LOCK:
        _SEARCH_CACHE[key] = (
            monotonic() + _CACHE_TTL_SECONDS,
            provider,
            list(results),
        )
        while len(_SEARCH_CACHE) > _CACHE_MAX_ENTRIES:
            oldest = min(
                _SEARCH_CACHE,
                key=lambda cache_key: _SEARCH_CACHE[cache_key][0],
            )
            _SEARCH_CACHE.pop(oldest, None)
    return results, False


class OnlineSearchWorker(QThread):
    results_ready = Signal(list, list)

    def __init__(
        self,
        providers: dict,
        provider_key: str,
        query: str,
        parent=None,
        timeout_seconds: float = 25.0,
        limit: int = 50,
        use_cache: bool = True,
        filters: dict | None = None,
        page: int = 0,
    ):
        super().__init__(parent)
        self.providers = providers
        self.provider_key = provider_key
        self.query = str(query or "").strip()
        self.timeout_seconds = max(0.1, float(timeout_seconds))
        self.limit = max(1, min(200, int(limit)))
        self.use_cache = bool(use_cache)
        raw_filters = {
            str(key): str(value).strip()
            for key, value in (filters or {}).items()
            if value not in (None, "", [], ())
        }
        self.match_field = raw_filters.pop("match_field", "any")
        self.filters = raw_filters
        self.page = max(0, int(page))
        self.cache_hits = 0
        self.cache_misses = 0
        self.results = []
        self.errors = []
        self.has_more = False

    def run(self):
        results = []
        errors = []
        self.cache_hits = 0
        self.cache_misses = 0
        self.has_more = False
        selected = (
            list(self.providers.items())
            if self.provider_key == "all"
            else [(self.provider_key, self.providers[self.provider_key])]
            if self.provider_key in self.providers
            else []
        )
        if self.filters:
            requested = set(self.filters)
            filter_errors = []
            compatible = []
            for name, provider in selected:
                supported = set(getattr(provider, "search_filter_keys", ()))
                if requested.issubset(supported):
                    compatible.append((name, provider))
                else:
                    missing = ", ".join(sorted(requested - supported))
                    filter_errors.append(
                        f"{name}: пропущен — источник не поддерживает фильтр ({missing})"
                    )
            selected = compatible
            errors.extend(filter_errors)
        if self.page > 0:
            pageable = []
            for name, provider in selected:
                if getattr(provider, "supports_pagination", False):
                    pageable.append((name, provider))
                else:
                    errors.append(
                        f"{name}: пропущен — источник не поддерживает страницы поиска"
                    )
            selected = pageable
        if not selected or self.isInterruptionRequested():
            if self.isInterruptionRequested():
                errors.extend(
                    f"{name}: поиск прерван" for name, _provider in selected
                )
            self.results = list(results)
            self.errors = list(errors)
            self.results_ready.emit(results, errors)
            return

        # Use daemon workers: provider socket timeouts may outlive the UI
        # deadline. Cancellation abandons outstanding requests without
        # blocking the Qt thread or preventing application shutdown.
        completed = Queue()

        def search_provider(index, name, provider):
            try:
                if self.use_cache:
                    provider_results, cache_hit = _provider_search_cached(
                        name, provider, self.query, self.limit,
                        filters=self.filters, offset=self.page * self.limit,
                    )
                elif self.filters or self.page > 0:
                    provider_results = list(provider.search(
                        self.query,
                        limit=self.limit,
                        filters=self.filters,
                        offset=self.page * self.limit,
                    ) or [])
                    cache_hit = False
                else:
                    provider_results = list(
                        provider.search(self.query, limit=self.limit) or []
                    )
                    cache_hit = False

                # Pagination is based on the provider's raw page, before the
                # local artist/title narrowing step.
                has_more = len(provider_results) >= self.limit

                # Audius/Jamendo search across both artist and title. Let the
                # explicit field selector narrow the returned rows without
                # pretending that every source exposes separate search fields.
                match_field = self.match_field
                if match_field in {"artist", "title"} and self.query:
                    needle = self.query.casefold()
                    def field_matches(track):
                        data = track.as_dict() if hasattr(track, "as_dict") else track
                        if not isinstance(data, dict):
                            return False
                        return needle in str(data.get(match_field) or "").casefold()
                    provider_results = [
                        item for item in provider_results if field_matches(item)
                    ]
                completed.put((index, provider_results, None, cache_hit, has_more))
            except Exception as exc:
                completed.put((index, [], f"{name}: {exc}", False, False))
            finally:
                _ACTIVE_PROVIDER_CALLS.release()

        for index, (name, provider) in enumerate(selected):
            if not _ACTIVE_PROVIDER_CALLS.acquire(blocking=False):
                completed.put((
                    index,
                    [],
                    f"{name}: слишком много незавершённых сетевых запросов",
                    False,
                    False,
                ))
                continue
            thread = Thread(
                target=search_provider,
                args=(index, name, provider),
                name=f"krai-online-{index}",
                daemon=True,
            )
            try:
                thread.start()
            except Exception as exc:
                _ACTIVE_PROVIDER_CALLS.release()
                completed.put((
                    index, [], f"{name}: не удалось запустить поиск: {exc}", False, False
                ))

        deadline = monotonic() + self.timeout_seconds
        received = {}
        while len(received) < len(selected) and not self.isInterruptionRequested():
            remaining = deadline - monotonic()
            if remaining <= 0:
                break
            try:
                index, provider_results, error, cache_hit, has_more = completed.get(
                    timeout=min(0.1, remaining)
                )
                received[index] = (provider_results, error, cache_hit, has_more)
            except Empty:
                continue

        for index, (name, _provider) in enumerate(selected):
            if index in received:
                provider_results, error, cache_hit, has_more = received[index]
                results.extend(provider_results)
                self.has_more = self.has_more or has_more
                if cache_hit:
                    self.cache_hits += 1
                else:
                    self.cache_misses += 1
                if error:
                    errors.append(error)
            elif self.isInterruptionRequested():
                errors.append(f"{name}: поиск прерван")
            else:
                errors.append(
                    f"{name}: поиск превысил лимит {self.timeout_seconds:g} с"
                )

        self.results = list(results)
        self.errors = list(errors)
        self.results_ready.emit(results, errors)
