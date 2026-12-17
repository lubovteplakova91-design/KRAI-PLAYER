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
    emitted = []
    worker.results_ready.connect(lambda results, errors: emitted.append((results, errors)))
    worker.start()
    cancel = Timer(0.08, worker.requestInterruption)
    cancel.start()
    assert worker.wait(2000)
    cancel.join()

    assert emitted
    results, errors = emitted[0]
    assert results == ["fast"]
    assert any("slow: поиск прерван" == error for error in errors)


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
