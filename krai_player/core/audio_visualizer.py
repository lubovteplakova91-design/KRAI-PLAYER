from PySide6.QtCore import QThread, Signal


class AudioSpectrumWorker(QThread):
    """Capture Windows speaker loopback and emit a smoothed 32-band FFT spectrum."""

    spectrum_ready = Signal(list)
    capture_error = Signal(str)

    SAMPLE_RATE = 48000
    BLOCK_SIZE = 2048
    BAND_COUNT = 32

    def __init__(self, parent=None):
        super().__init__(parent)
    def stop_capture(self):
        """Request recorder shutdown; the context manager releases WASAPI on exit."""
        self.requestInterruption()

    def run(self):
        try:
            import soundcard as sc

            speaker = sc.default_speaker()
            if speaker is None:
                raise RuntimeError("Windows не сообщил устройство вывода звука.")
            loopback = sc.get_microphone(id=str(speaker.name), include_loopback=True)
            if loopback is None:
                raise RuntimeError("Не найден WASAPI loopback для устройства вывода.")
            self._capture(loopback)
        except Exception as exc:
            self.capture_error.emit(
                f"Не удалось получить частотный спектр Windows WASAPI: {exc}"
            )

    def _capture(self, loopback):
        # NumPy is only needed for audio visualization, not player startup.
        import numpy as np

        window = np.hanning(self.BLOCK_SIZE).astype(np.float32)
        frequencies = np.fft.rfftfreq(self.BLOCK_SIZE, d=1.0 / self.SAMPLE_RATE)
        edges = np.geomspace(35.0, 17000.0, self.BAND_COUNT + 1)
        # Keep the 0.015 visual floor exact; float32 rounds it slightly below the UI contract.
        smooth = np.full(self.BAND_COUNT, 0.015, dtype=np.float64)
        window_gain = max(float(window.sum()) / 2.0, 1.0)

        with loopback.recorder(
            samplerate=self.SAMPLE_RATE,
            channels=2,
            blocksize=self.BLOCK_SIZE,
        ) as recorder:
            while not self.isInterruptionRequested():
                samples = recorder.record(numframes=self.BLOCK_SIZE)
                if samples is None or len(samples) == 0:
                    continue

                audio = np.asarray(samples, dtype=np.float32)
                if audio.ndim > 1:
                    if audio.shape[0] < self.BLOCK_SIZE:
                        audio = np.pad(
                            audio,
                            ((0, self.BLOCK_SIZE - audio.shape[0]), (0, 0)),
                        )
                    elif audio.shape[0] > self.BLOCK_SIZE:
                        audio = audio[-self.BLOCK_SIZE:, :]

                    # Measure channel energy independently. Downmixing to mono can
                    # cancel low frequencies when stereo channels are out of phase.
                    channel_fft = np.fft.rfft(audio * window[:, None], axis=0)
                    fft = np.sqrt(
                        np.mean(np.square(np.abs(channel_fft)), axis=1)
                    ) / window_gain
                else:
                    if audio.size < self.BLOCK_SIZE:
                        audio = np.pad(audio, (0, self.BLOCK_SIZE - audio.size))
                    elif audio.size > self.BLOCK_SIZE:
                        audio = audio[-self.BLOCK_SIZE:]
                    fft = np.abs(np.fft.rfft(audio * window)) / window_gain
                for index in range(self.BAND_COUNT):
                    first = int(np.searchsorted(frequencies, edges[index], side="left"))
                    last = int(np.searchsorted(frequencies, edges[index + 1], side="right"))
                    first = min(max(first, 0), len(fft) - 1)
                    last = min(max(last, first + 1), len(fft))
                    band = fft[first:last]
                    level = float(np.sqrt(np.mean(np.square(band)))) if band.size else 0.0
                    decibels = 20.0 * np.log10(max(level, 1e-7))
                    normalized = np.clip((decibels + 78.0) / 60.0, 0.0, 1.0)
                    target = float(normalized ** 0.68)
                    smoothing = 0.66 if target > smooth[index] else 0.23
                    smooth[index] = float(np.clip(
                        smooth[index] + (target - smooth[index]) * smoothing,
                        0.015,
                        1.0,
                    ))

                self.spectrum_ready.emit([float(v) for v in smooth])
