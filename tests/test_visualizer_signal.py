"""Deterministic synthetic-signal tests for the 32-band live visualizer."""
import sys
from types import SimpleNamespace

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from krai_player.core.audio_visualizer import AudioSpectrumWorker
from krai_player.ui.widgets import NeonVisualizerWidget


class OneBlockRecorder:
    def __init__(self, worker, samples):
        self.worker = worker
        self.samples = samples
        self.closed = False
        self.calls = 0

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.closed = True

    def record(self, numframes):
        assert numframes == AudioSpectrumWorker.BLOCK_SIZE
        self.calls += 1
        # Ask the worker to stop after this block. _capture still processes
        # this final block, emits one spectrum packet and exits cleanly.
        self.worker.requestInterruption()
        return self.samples


class OneBlockLoopback:
    def __init__(self, recorder):
        self._recorder = recorder
        self.kwargs = None

    def recorder(self, **kwargs):
        self.kwargs = kwargs
        return self._recorder


def capture_once(monkeypatch, samples):
    worker = AudioSpectrumWorker()
    output = []
    worker.spectrum_ready.connect(output.append, Qt.ConnectionType.DirectConnection)
    recorder = OneBlockRecorder(worker, samples)
    loopback = OneBlockLoopback(recorder)
    fake_soundcard = SimpleNamespace(
        default_speaker=lambda: SimpleNamespace(name="Synthetic Speakers"),
        get_microphone=lambda **_kwargs: loopback,
    )
    monkeypatch.setitem(sys.modules, "soundcard", fake_soundcard)

    worker.start()
    assert worker.wait(5000), "synthetic WASAPI loopback worker did not stop"

    return output, recorder, loopback


def _app():
    return QApplication.instance() or QApplication([])


def test_fft_preserves_stereo_antiphase_signal_and_returns_32_finite_bands(monkeypatch):
    sample_rate = AudioSpectrumWorker.SAMPLE_RATE
    block_size = AudioSpectrumWorker.BLOCK_SIZE
    time_axis = np.arange(block_size, dtype=np.float32) / sample_rate
    tone = 0.9 * np.sin(2.0 * np.pi * 1000.0 * time_axis)
    # The channels are exact opposites. A naive mono downmix would cancel
    # the signal; channel-energy aggregation must still show the 1 kHz tone.
    stereo = np.column_stack((tone, -tone)).astype(np.float32)

    packets, recorder, loopback = capture_once(monkeypatch, stereo)

    assert recorder.closed
    assert recorder.calls == 1
    assert loopback.kwargs == {
        "samplerate": 48000,
        "channels": 2,
        "blocksize": 2048,
    }
    assert len(packets) == 1
    spectrum = packets[0]
    assert len(spectrum) == AudioSpectrumWorker.BAND_COUNT == 32
    assert all(np.isfinite(value) and 0.015 <= value <= 1.0 for value in spectrum)

    edges = np.geomspace(35.0, 17000.0, AudioSpectrumWorker.BAND_COUNT + 1)
    target_band = int(np.searchsorted(edges, 1000.0, side="right") - 1)
    assert spectrum[target_band] > 0.5
    assert max(spectrum) == spectrum[target_band]


def test_fft_separates_low_and_high_frequency_tones_into_distinct_bands(monkeypatch):
    sample_rate = AudioSpectrumWorker.SAMPLE_RATE
    block_size = AudioSpectrumWorker.BLOCK_SIZE
    time_axis = np.arange(block_size, dtype=np.float32) / sample_rate
    tone = (
        0.35 * np.sin(2.0 * np.pi * 100.0 * time_axis)
        + 0.35 * np.sin(2.0 * np.pi * 8000.0 * time_axis)
    )
    stereo = np.column_stack((tone, tone)).astype(np.float32)

    packets, recorder, _loopback = capture_once(monkeypatch, stereo)

    assert recorder.closed
    spectrum = packets[0]
    assert len(spectrum) == 32
    edges = np.geomspace(35.0, 17000.0, 33)
    low_band = int(np.searchsorted(edges, 100.0, side="right") - 1)
    high_band = int(np.searchsorted(edges, 8000.0, side="right") - 1)

    assert low_band < high_band
    assert spectrum[low_band] > 0.1
    assert spectrum[high_band] > 0.1
    assert spectrum[low_band] < 1.0
    assert spectrum[high_band] < 1.0


def test_visualizer_sanitizes_fft_values_and_keeps_every_bar_bounded():
    _app()
    widget = NeonVisualizerWidget()
    widget.set_playback_active(True)
    widget._animation_timer.stop()

    widget.update_bars([float("nan"), float("inf"), -5.0, 3.0] + [0.5] * 28)

    assert len(widget._target_bars) == 32
    assert widget._target_bars[:4] == [0.015, 0.015, 0.015, 1.0]
    assert all(0.015 <= value <= 1.0 for value in widget._target_bars)

    widget._advance_animation()
    assert len(widget.bars) == 32
    assert all(np.isfinite(value) and 0.015 <= value <= 1.0 for value in widget.bars)
    widget._animation_timer.stop()
    widget.deleteLater()


def test_bass_pulse_responds_to_energy_attack_and_decays_without_new_input():
    _app()
    widget = NeonVisualizerWidget()
    widget.set_playback_active(True)
    widget._animation_timer.stop()
    widget._target_bars = [0.9] * 5 + [0.015] * 27
    widget._previous_bass_input = 0.015
    widget._bass_energy = 0.015
    widget._bass_pulse = 0.0

    widget._advance_animation()
    attack = widget._bass_pulse
    energy = widget._bass_energy

    assert attack > 0.5
    assert energy > 0.1

    widget._target_bars = [0.015] * 32
    widget._advance_animation()
    assert widget._bass_pulse < attack
    assert widget._bass_energy < energy

    widget._animation_timer.stop()
    widget.deleteLater()


def test_visualizer_freezes_its_phase_when_playback_is_inactive():
    _app()
    widget = NeonVisualizerWidget()
    widget.set_playback_active(False)
    widget._animation_timer.stop()
    phase = widget._phase

    for _ in range(20):
        widget._advance_animation()

    assert widget._phase == phase
    widget._animation_timer.stop()
    widget.deleteLater()
