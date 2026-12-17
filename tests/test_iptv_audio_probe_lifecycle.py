from types import SimpleNamespace

from krai_player.ui.main_window import KraiMainWindow


class FakeProbeWorker:
    def __init__(self, *, running=True, interrupted=False):
        self.running = running
        self.interrupted = interrupted
        self.stop_calls = 0
        self.wait_calls = []
        self.deleted = False

    def isRunning(self):
        return self.running

    def isInterruptionRequested(self):
        return self.interrupted

    def stop_capture(self):
        self.stop_calls += 1
        self.interrupted = True

    def wait(self, timeout):
        self.wait_calls.append(timeout)
        raise AssertionError("The IPTV probe must never wait in the GUI thread")

    def deleteLater(self):
        self.deleted = True


def test_iptv_probe_stop_is_non_blocking_and_retains_worker():
    worker = FakeProbeWorker()
    owner = SimpleNamespace(
        iptv_audio_probe_generation=4,
        iptv_audio_monitor=worker,
        _iptv_audio_probe_wanted=True,
        _iptv_audio_probe_restart=True,
    )

    KraiMainWindow._stop_iptv_audio_probe(owner)

    assert owner.iptv_audio_probe_generation == 5
    assert owner._iptv_audio_probe_wanted is False
    assert owner._iptv_audio_probe_restart is False
    assert worker.stop_calls == 1
    assert worker.wait_calls == []
    # Keep a strong reference until the QThread's finished slot runs.
    assert owner.iptv_audio_monitor is worker


def test_iptv_probe_reuses_a_healthy_system_loopback_worker(monkeypatch):
    scheduled = []
    monkeypatch.setattr(
        "krai_player.ui.main_window.QTimer.singleShot",
        lambda delay, callback: scheduled.append((delay, callback)),
    )
    worker = FakeProbeWorker(running=True, interrupted=False)
    owner = SimpleNamespace(
        _shutdown_requested=False,
        iptv_audio_probe_generation=2,
        iptv_audio_probe_error=True,
        iptv_audio_probe_samples=99,
        iptv_audio_probe_peak=1.0,
        _iptv_audio_probe_wanted=False,
        _iptv_audio_probe_restart=False,
        iptv_audio_monitor=worker,
        iptv_current_channel={},
    )

    KraiMainWindow._start_iptv_audio_probe(owner)

    assert owner.iptv_audio_probe_generation == 3
    assert owner.iptv_audio_probe_error is False
    assert owner.iptv_audio_probe_samples == 0
    assert owner.iptv_audio_probe_peak == 0.0
    assert owner._iptv_audio_probe_wanted is True
    assert owner.iptv_audio_monitor is worker
    assert worker.stop_calls == 0
    assert worker.wait_calls == []
    assert len(scheduled) == 1
    assert scheduled[0][0] == 6000


def test_iptv_probe_restart_is_deferred_until_previous_qthread_finished():
    old_worker = FakeProbeWorker(running=True, interrupted=True)
    launched = []
    owner = SimpleNamespace(
        sender=lambda: old_worker,
        iptv_audio_monitor=old_worker,
        _iptv_audio_probe_restart=True,
        _iptv_audio_probe_wanted=True,
        _shutdown_requested=False,
        iptv_audio_probe_generation=17,
        _launch_iptv_audio_probe_worker=lambda generation: launched.append(generation),
    )

    KraiMainWindow._on_iptv_audio_probe_worker_finished(owner)

    assert old_worker.deleted is True
    assert owner.iptv_audio_monitor is None
    assert owner._iptv_audio_probe_restart is False
    assert launched == [17]


def test_iptv_probe_is_in_application_background_worker_close_barrier():
    worker = FakeProbeWorker(running=True)
    owner = SimpleNamespace(
        online_worker=None,
        online_test_worker=None,
        radio_worker=None,
        _radio_check_worker=None,
        radio_click_workers=(),
        discovery_worker=None,
        scanner=None,
        engine=SimpleNamespace(_spectrum_worker=None),
        iptv_audio_monitor=worker,
    )

    active = KraiMainWindow._active_background_workers(owner)

    assert active == [worker]



def test_stopping_iptv_probe_ignores_late_spectrum_and_error_signals():
    worker = FakeProbeWorker(running=True, interrupted=True)
    spectrum_calls = []
    error_calls = []
    owner = SimpleNamespace(
        iptv_audio_monitor=worker,
        _on_iptv_audio_spectrum=lambda values: spectrum_calls.append(values),
        _on_iptv_audio_probe_error=lambda message: error_calls.append(message),
    )

    KraiMainWindow._on_iptv_audio_spectrum_from_worker(owner, worker, [0.8])
    KraiMainWindow._on_iptv_audio_probe_error_from_worker(owner, worker, "late error")

    assert spectrum_calls == []
    assert error_calls == []
