from types import SimpleNamespace

from krai_player.ui.main_window import KraiMainWindow


class FakeSignal:
    def __init__(self):
        self.callbacks = []

    def connect(self, callback):
        self.callbacks.append(callback)

    def emit(self):
        for callback in list(self.callbacks):
            callback()


class FakeWorker:
    def __init__(self):
        self.running = True
        self.finished = FakeSignal()
        self.interruption_requested = False
        self.cancelled = False

    def isRunning(self):
        return self.running

    def requestInterruption(self):
        self.interruption_requested = True

    def cancel(self):
        self.cancelled = True


def test_window_waits_for_online_and_scan_workers_before_close():
    online = FakeWorker()
    scanner = FakeWorker()
    spectrum = FakeWorker()
    close_calls = []
    enabled = []

    owner = SimpleNamespace(
        online_worker=online,
        scanner=scanner,
        engine=SimpleNamespace(_spectrum_worker=spectrum),
        _pending_folder_scans=[(["C:/Music"], None)],
        _shutdown_requested=False,
        setEnabled=lambda value: enabled.append(bool(value)),
        close=lambda: close_calls.append(True),
    )
    owner._active_background_workers = (
        lambda: KraiMainWindow._active_background_workers(owner)
    )
    owner._finish_close_after_workers = (
        lambda: KraiMainWindow._finish_close_after_workers(owner)
    )

    assert KraiMainWindow._request_background_worker_shutdown(owner) is True
    assert owner._shutdown_requested is True
    assert owner._pending_folder_scans == []
    assert enabled == [False]
    assert online.interruption_requested is True
    assert scanner.cancelled is True
    assert spectrum.interruption_requested is True
    assert close_calls == []

    online.running = False
    online.finished.emit()
    assert close_calls == []

    scanner.running = False
    scanner.finished.emit()
    assert close_calls == []

    spectrum.running = False
    spectrum.finished.emit()
    assert close_calls == [True]


def test_window_does_not_enter_shutdown_when_no_worker_is_running():
    owner = SimpleNamespace(
        online_worker=None,
        scanner=None,
        _shutdown_requested=False,
    )
    owner._active_background_workers = (
        lambda: KraiMainWindow._active_background_workers(owner)
    )

    assert KraiMainWindow._request_background_worker_shutdown(owner) is False
    assert owner._shutdown_requested is False


def test_shutdown_blocks_delayed_external_folder_open(tmp_path):
    late_folder = tmp_path / "scheduled-after-close"
    late_folder.mkdir()
    owner = SimpleNamespace(_shutdown_requested=True)

    assert KraiMainWindow.open_external_paths(owner, [str(late_folder)]) is None
