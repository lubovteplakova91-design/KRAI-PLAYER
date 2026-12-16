import sys
import time
from types import SimpleNamespace

import numpy as np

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
