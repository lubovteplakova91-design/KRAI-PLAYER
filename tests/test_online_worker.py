from threading import Barrier

from krai_player.ui.online_worker import OnlineSearchWorker


class Provider:
    def __init__(self, name, barrier, result=None, error=None):
        self.name = name
        self.barrier = barrier
        self.result = result
        self.error = error

    def search(self, query, limit=50):
        assert query == "test query"
        assert limit == 50
        self.barrier.wait(timeout=3)
        if self.error:
            raise RuntimeError(self.error)
        return [self.result]


def test_all_online_providers_are_queried_concurrently_and_keep_order():
    barrier = Barrier(3)
    providers = {
        "first": Provider("first", barrier, result="first-result"),
        "second": Provider("second", barrier, result="second-result"),
        "third": Provider("third", barrier, result="third-result"),
    }
    worker = OnlineSearchWorker(providers, "all", "test query")
    emitted = []
    worker.results_ready.connect(lambda results, errors: emitted.append((results, errors)))

    worker.run()

    assert emitted == [(
        ["first-result", "second-result", "third-result"],
        [],
    )]


def test_online_worker_reports_provider_errors_without_losing_other_results():
    barrier = Barrier(2)
    providers = {
        "healthy": Provider("healthy", barrier, result="track"),
        "unavailable": Provider("unavailable", barrier, error="API unavailable"),
    }
    worker = OnlineSearchWorker(providers, "all", "test query")
    emitted = []
    worker.results_ready.connect(lambda results, errors: emitted.append((results, errors)))

    worker.run()

    assert emitted == [(["track"], ["unavailable: API unavailable"])]


def test_online_worker_can_query_a_single_selected_provider():
    class SingleProvider:
        def search(self, query, limit=50):
            return [(query, limit)]

    worker = OnlineSearchWorker(
        {"one": SingleProvider(), "other": object()},
        "one",
        "solo",
    )
    emitted = []
    worker.results_ready.connect(lambda results, errors: emitted.append((results, errors)))

    worker.run()

    assert emitted == [([("solo", 50)], [])]


def test_slow_provider_is_reported_at_deadline_without_blocking_other_results():
    from time import sleep

    class SlowProvider:
        def search(self, query, limit=50):
            sleep(0.25)
            return ["too-late"]

    class FastProvider:
        def search(self, query, limit=50):
            return ["fast-result"]

    worker = OnlineSearchWorker(
        {"slow": SlowProvider(), "fast": FastProvider()},
        "all",
        "test query",
        timeout_seconds=0.05,
    )
    emitted = []
    worker.results_ready.connect(lambda results, errors: emitted.append((results, errors)))

    worker.run()

    assert emitted == [(
        ["fast-result"],
        ["slow: поиск превысил лимит 0.1 с"],
    )]



def test_online_worker_can_use_a_small_limit_for_connection_checks():
    class SingleProvider:
        def search(self, query, limit=50):
            return [(query, limit)]

    worker = OnlineSearchWorker(
        {"one": SingleProvider()}, "all", "KRAI PLAYER", limit=1
    )
    emitted = []
    worker.results_ready.connect(lambda results, errors: emitted.append((results, errors)))

    worker.run()

    assert emitted == [([("KRAI PLAYER", 1)], [])]



def test_online_worker_caches_successful_results_for_same_provider_and_query():
    from krai_player.ui import online_worker

    online_worker.clear_online_search_cache()

    class CountingProvider:
        def __init__(self):
            self.calls = 0

        def search(self, query, limit=50):
            self.calls += 1
            return [(query, limit)]

    provider = CountingProvider()
    first = OnlineSearchWorker({"one": provider}, "all", "Cache Me")
    first.run()
    second = OnlineSearchWorker({"one": provider}, "all", "Cache Me")
    second.run()

    assert provider.calls == 1
    assert first.cache_misses == 1
    assert first.cache_hits == 0
    assert second.cache_hits == 1
    assert second.cache_misses == 0

    online_worker.clear_online_search_cache()


def test_online_worker_cache_expires_after_ttl(monkeypatch):
    from krai_player.ui import online_worker

    online_worker.clear_online_search_cache()
    clock = [100.0]
    monkeypatch.setattr(online_worker, "monotonic", lambda: clock[0])

    class CountingProvider:
        def __init__(self):
            self.calls = 0

        def search(self, query, limit=50):
            self.calls += 1
            return ["cached"]

    provider = CountingProvider()
    OnlineSearchWorker({"one": provider}, "all", "expire").run()
    clock[0] += online_worker._CACHE_TTL_SECONDS + 1
    second = OnlineSearchWorker({"one": provider}, "all", "expire")
    second.run()

    assert provider.calls == 2
    assert second.cache_misses == 1
    assert second.cache_hits == 0
    online_worker.clear_online_search_cache()


def test_online_worker_cancellation_returns_completed_provider_results():
    from threading import Timer
    from time import sleep

    class FastProvider:
        def search(self, query, limit=50):
            return ["fast"]

    class SlowProvider:
        def search(self, query, limit=50):
            sleep(0.5)
            return ["slow"]

    worker = OnlineSearchWorker(
        {"fast": FastProvider(), "slow": SlowProvider()},
        "all",
        "cancel",
        timeout_seconds=2,
    )
    worker.start()
    cancel = Timer(0.08, worker.requestInterruption)
    cancel.start()
    assert worker.wait(2000)
    cancel.join()

    assert worker.results == ["fast"]
    assert any("slow: поиск прерван" == error for error in worker.errors)


def test_online_search_cancel_action_requests_interruption():
    from types import SimpleNamespace
    from krai_player.ui.main_window import KraiMainWindow

    calls = []
    worker = SimpleNamespace(
        isRunning=lambda: True,
        requestInterruption=lambda: calls.append("cancel"),
    )
    label = SimpleNamespace(setText=lambda value: calls.append(value))
    button = SimpleNamespace(setEnabled=lambda value: calls.append(value))
    owner = SimpleNamespace(
        online_worker=worker,
        online_cancel_button=button,
        online_status_lbl=label,
    )

    KraiMainWindow.cancel_online_search(owner)

    assert calls == [
        "cancel",
        False,
        "Отменяем поиск; уже завершившиеся источники сохранят результаты…",
    ]



def test_online_worker_can_bypass_cache_for_explicit_connection_check():
    from krai_player.ui import online_worker

    online_worker.clear_online_search_cache()

    class CountingProvider:
        def __init__(self):
            self.calls = 0

        def search(self, query, limit=50):
            self.calls += 1
            return ["fresh"]

    provider = CountingProvider()
    OnlineSearchWorker({"one": provider}, "all", "force", use_cache=False).run()
    OnlineSearchWorker({"one": provider}, "all", "force", use_cache=False).run()

    assert provider.calls == 2
    online_worker.clear_online_search_cache()


def test_online_worker_passes_native_genre_mood_filters_to_supported_provider():
    seen = []

    class FilterProvider:
        search_filter_keys = frozenset({"genre", "mood"})
        supports_pagination = True

        def search(self, query, limit=50, filters=None, offset=0):
            seen.append((query, limit, filters, offset))
            return ["filtered-track"]

    worker = OnlineSearchWorker(
        {"Audius": FilterProvider()}, "all", "",
        filters={"genre": "Rock", "mood": "Грустная музыка"},
        page=2,
    )
    emitted = []
    worker.results_ready.connect(lambda results, errors: emitted.append((results, errors)))

    worker.run()

    assert seen == [(
        "", 50, {"genre": "Rock", "mood": "Грустная музыка"}, 100
    )]
    assert emitted == [(["filtered-track"], [])]


def test_online_worker_skips_sources_that_cannot_apply_selected_filters():
    calls = []

    class MetadataProvider:
        def search(self, query, limit=50):
            calls.append(query)
            return ["unfiltered"]

    worker = OnlineSearchWorker(
        {"MusicBrainz": MetadataProvider()}, "all", "jazz",
        filters={"mood": "Спокойная"},
    )
    emitted = []
    worker.results_ready.connect(lambda results, errors: emitted.append((results, errors)))

    worker.run()

    assert calls == []
    assert emitted[0][0] == []
    assert any("не поддерживает фильтр" in error for error in emitted[0][1])


def test_online_worker_can_filter_matches_by_artist_or_title():
    class SearchProvider:
        def search(self, query, limit=50):
            return [
                {"title": "Another Song", "artist": "Test Artist"},
                {"title": "Test Song", "artist": "Other Artist"},
            ]

    worker = OnlineSearchWorker(
        {"one": SearchProvider()}, "all", "test",
        filters={"match_field": "artist"},
    )
    emitted = []
    worker.results_ready.connect(lambda results, errors: emitted.append((results, errors)))

    worker.run()

    assert emitted == [(
        [{"title": "Another Song", "artist": "Test Artist"}], []
    )]


def test_online_worker_requests_only_supported_provider_pages():
    calls = []

    class PageableProvider:
        supports_pagination = True

        def search(self, query, limit=50, filters=None, offset=0):
            calls.append(offset)
            return ["page-2"]

    class LegacyProvider:
        def search(self, query, limit=50):
            calls.append("legacy")
            return ["duplicate-page"]

    worker = OnlineSearchWorker(
        {"Audius": PageableProvider(), "Legacy": LegacyProvider()},
        "all", "song", page=1,
    )
    emitted = []
    worker.results_ready.connect(lambda results, errors: emitted.append((results, errors)))

    worker.run()

    assert calls == [50]
    assert emitted[0][0] == ["page-2"]
    assert any("не поддерживает страницы поиска" in error for error in emitted[0][1])
