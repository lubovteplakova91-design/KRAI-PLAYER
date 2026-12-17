from types import SimpleNamespace

from krai_player.core.engine import KraiPlaybackEngine


class _FakeVlcState:
    Playing = "playing"


class _FakePlayer:
    def __init__(self, *, position=0, duration=0, ratio=0.0):
        self.position = position
        self.duration = duration
        self.ratio = ratio

    def get_state(self):
        return _FakeVlcState.Playing

    def get_length(self):
        return self.duration

    def get_time(self):
        return self.position

    def get_position(self):
        return self.ratio


def _engine(monkeypatch, player):
    monkeypatch.setattr(KraiPlaybackEngine, "_init_vlc", lambda self: None)
    engine = KraiPlaybackEngine()
    engine.poll_timer.stop()
    engine.vlc = SimpleNamespace(State=_FakeVlcState)
    engine.player = player
    engine._last_state = "playing"
    return engine


def test_position_signal_updates_elapsed_time_when_duration_is_unknown(monkeypatch):
    engine = _engine(monkeypatch, _FakePlayer(position=15_000, duration=0))
    updates = []
    engine.position_changed.connect(lambda current, duration: updates.append((current, duration)))

    engine._on_poll()

    assert updates == [(15_000, 0)]
    assert engine._last_media_position_ms == 15_000
    engine.poll_timer.stop()


def test_monotonic_fallback_emits_elapsed_time_when_vlc_clock_is_stuck(monkeypatch):
    engine = _engine(monkeypatch, _FakePlayer(position=0, duration=0, ratio=0.0))
    engine._position_clock_started_at = 100.0
    monkeypatch.setattr("krai_player.core.engine.time.monotonic", lambda: 102.5)
    updates = []
    engine.position_changed.connect(lambda current, duration: updates.append((current, duration)))

    engine._on_poll()

    assert updates == [(2_500, 0)]
    assert engine._last_media_position_ms == 2_500
    engine.poll_timer.stop()
