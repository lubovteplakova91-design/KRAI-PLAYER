from types import SimpleNamespace

from krai_player.ui.iptv_worker import IPTVImportWorker
from krai_player.ui import main_window


class FakeResponse:
    def __init__(self):
        self.closed = False

    def close(self):
        self.closed = True


class FakeLabel:
    def __init__(self):
        self.value = ""

    def setText(self, value):
        self.value = str(value)


class FakeWorker:
    def __init__(self, running=True):
        self.running = running
        self.cancel_calls = 0

    def isRunning(self):
        return self.running

    def cancel(self):
        self.cancel_calls += 1


def test_iptv_import_worker_cancel_closes_in_flight_response():
    worker = IPTVImportWorker("playlist", "http://127.0.0.1:1234/list.m3u")
    response = FakeResponse()
    worker._set_active_response(response)

    worker.cancel()

    assert worker._cancel_event.is_set()
    assert response.closed is True


def test_new_iptv_import_cancels_running_request_and_queues_latest():
    running = FakeWorker()
    owner = SimpleNamespace(
        _shutdown_requested=False,
        iptv_import_worker=running,
        iptv_import_generation=4,
        iptv_queued_import=None,
        iptv_status_lbl=FakeLabel(),
    )

    main_window.KraiMainWindow._start_iptv_import(
        owner, "epg", "https://guide.example/guide.xml", source_id="guide-source"
    )

    assert running.cancel_calls == 1
    assert owner.iptv_import_generation == 5
    assert owner.iptv_queued_import == (
        "epg", "https://guide.example/guide.xml", "guide-source"
    )
    assert "Отменяем предыдущую загрузку" in owner.iptv_status_lbl.value


def test_iptv_import_worker_is_in_application_shutdown_barrier():
    worker = FakeWorker(running=True)
    owner = SimpleNamespace(
        online_worker=None,
        online_test_worker=None,
        radio_worker=None,
        _radio_check_worker=None,
        radio_click_workers=(),
        discovery_worker=None,
        scanner=None,
        iptv_import_worker=worker,
        engine=SimpleNamespace(_spectrum_worker=None),
        iptv_audio_monitor=None,
    )

    assert main_window.KraiMainWindow._active_background_workers(owner) == [worker]



def test_stale_iptv_import_result_is_ignored_before_touching_widgets():
    worker = SimpleNamespace(_iptv_import_generation=4)
    applied = []
    owner = SimpleNamespace(
        sender=lambda: worker,
        iptv_import_generation=5,
        _shutdown_requested=False,
        _on_iptv_import_completed=lambda *args: applied.append(args),
    )

    main_window.KraiMainWindow._on_iptv_import_worker_completed(
        owner, "playlist", [{"name": "stale"}], ""
    )

    assert applied == []


def test_iptv_import_finished_slot_uses_sender_generation_and_releases_worker():
    worker = SimpleNamespace(
        _iptv_import_generation=9,
        deleteLater=lambda: released.append(True),
    )
    released = []
    owner = SimpleNamespace(
        sender=lambda: worker,
        iptv_import_worker=worker,
        _shutdown_requested=True,
        iptv_queued_import=None,
        iptv_import_generation=9,
    )

    main_window.KraiMainWindow._on_iptv_import_worker_finished(owner)

    assert owner.iptv_import_worker is None
    assert released == [True]
