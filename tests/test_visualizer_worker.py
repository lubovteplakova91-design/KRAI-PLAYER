import sys
import time
from types import SimpleNamespace

import numpy as np
import pytest

from krai_player.core.audio_visualizer import AudioSpectrumWorker


class FakeRecorder:
    def __init__(self):
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.closed = True

    def record(self, numframes):
        time.sleep(0.002)
        return np.zeros((numframes, 2), dtype=np.float32)


class FakeLoopback:
    def __init__(self):
        self.recorder_instance = FakeRecorder()

    def recorder(self, **kwargs):
        return self.recorder_instance


def test_stop_capture_exits_recorder_context(monkeypatch):
    loopback = FakeLoopback()
    fake_soundcard = SimpleNamespace(
        default_speaker=lambda: SimpleNamespace(name="Test Speakers"),
        get_microphone=lambda **kwargs: loopback,
    )
    monkeypatch.setitem(sys.modules, "soundcard", fake_soundcard)

    worker = AudioSpectrumWorker()
    worker.start()
    deadline = time.monotonic() + 1.0
    while not worker.isRunning() and time.monotonic() < deadline:
        time.sleep(0.005)

    time.sleep(0.03)
    worker.stop_capture()
    assert worker.wait(2500)
    assert loopback.recorder_instance.closed


class FakeWorker:
    def __init__(self):
        self.stopped = False
        self.deleted = False

    def isRunning(self):
        return True

    def stop_capture(self):
        self.stopped = True

    def wait(self, timeout):
        return True

    def deleteLater(self):
        self.deleted = True


def test_engine_stops_loopback_capture_when_muted(monkeypatch):
    from krai_player.core.engine import KraiPlaybackEngine

    monkeypatch.setattr(KraiPlaybackEngine, "_init_vlc", lambda self: None)
    engine = KraiPlaybackEngine()
    engine.poll_timer.stop()
    engine.current_media_info = {"media_type": "audio"}
    engine._last_state = "playing"
    worker = FakeWorker()
    engine._spectrum_worker = worker

    engine.set_mute(True)

    assert worker.stopped
    assert worker.deleted
    assert engine._spectrum_worker is None
    engine.release()


class FakePlayer:
    def is_playing(self):
        return True

    def get_time(self):
        return 123

    def pause(self):
        pass

    def stop(self):
        pass

    def release(self):
        pass

    def audio_set_mute(self, muted):
        pass

    def audio_set_volume(self, value):
        pass


@pytest.mark.parametrize("action", ["pause", "stop"])
def test_engine_stops_loopback_capture_on_pause_and_stop(monkeypatch, action):
    from krai_player.core.engine import KraiPlaybackEngine

    monkeypatch.setattr(KraiPlaybackEngine, "_init_vlc", lambda self: None)
    engine = KraiPlaybackEngine()
    engine.poll_timer.stop()
    engine.player = FakePlayer()
    engine.current_media_info = {"media_type": "audio"}
    engine._last_state = "playing"
    engine.get_position_ms = lambda: 123
    worker = FakeWorker()
    engine._spectrum_worker = worker

    getattr(engine, action)()

    assert worker.stopped
    assert worker.deleted
    assert engine._spectrum_worker is None
    engine.release()
