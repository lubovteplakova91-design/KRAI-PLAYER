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
