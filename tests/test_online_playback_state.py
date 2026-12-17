from types import SimpleNamespace

from krai_player.core.engine import KraiPlaybackEngine


class FakePlayer:
    def __init__(self, state):
        self.state = state
        self.media = None
        self.play_calls = 0
        self.pause_calls = 0
        self.time_ms = 250

    def get_state(self):
        return self.state

    def set_media(self, media):
        self.media = media

    def play(self):
        self.play_calls += 1
        self.state = FakeState.Opening
        return 0

    def pause(self):
        self.pause_calls += 1
        self.state = FakeState.Paused

    def is_playing(self):
        return self.state == FakeState.Playing

    def get_length(self):
        return 10_000

    def get_time(self):
        return self.time_ms

    def get_position(self):
        return 0.025

    def set_time(self, value):
        self.time_ms = value

    def get_media(self):
        return self.media


class FakeInstance:
    def media_new_location(self, url):
        return ("remote", url)

    def media_new(self, path):
        return ("local", path)


class FakeState:
    Opening = "opening"
    Buffering = "buffering"
    Playing = "playing"
    Paused = "paused"
    Stopped = "stopped"
    Ended = "ended"
    Error = "error"
    NothingSpecial = "nothing"


def make_engine(monkeypatch, initial_state=FakeState.Stopped):
    monkeypatch.setattr(KraiPlaybackEngine, "_init_vlc", lambda self: None)
    engine = KraiPlaybackEngine()
    engine.poll_timer.stop()
    engine.vlc = SimpleNamespace(State=FakeState, Meta=SimpleNamespace())
    engine.instance = FakeInstance()
    engine.player = FakePlayer(initial_state)
    monkeypatch.setattr(engine, "_start_audio_spectrum", lambda: None)
    monkeypatch.setattr(engine, "_set_audio_spectrum_active", lambda _active: None)
    monkeypatch.setattr(engine, "_apply_equalizer", lambda: None)
    monkeypatch.setattr(engine, "_autodetect_external_subtitle", lambda _path: None)
    return engine


def test_online_load_reports_opening_until_libvlc_confirms_playing(monkeypatch):
    engine = make_engine(monkeypatch)
    states = []
    engine.state_changed.connect(states.append)

    engine.load_and_play(
        "https://audio.example/stream.mp3",
        {"media_type": "audio", "title": "Live catalog item", "is_online": True},
    )

    assert engine._last_state == "opening"
    assert engine.is_playing() is False
    assert states == ["opening"]
    assert engine.player.media == ("remote", "https://audio.example/stream.mp3")

    engine.player.state = FakeState.Playing
    engine._on_poll()

    assert engine._last_state == "playing"
    assert engine.is_playing() is True
    assert states[-1] == "playing"


def test_pause_requested_during_opening_is_applied_after_decode_starts(monkeypatch):
    engine = make_engine(monkeypatch)
    states = []
    engine.state_changed.connect(states.append)
    engine.load_and_play(
        "https://audio.example/stream.mp3",
        {"media_type": "audio", "title": "Startup pause", "is_online": True},
    )

    engine.toggle_play_pause()
    assert engine._pending_start_paused is True
    assert engine.is_playing() is False

    engine.player.state = FakeState.Playing
    engine._on_poll()

    assert engine.player.state == FakeState.Paused
    assert engine._last_state == "paused"
    assert states[-1] == "paused"


def test_resume_from_paused_waits_for_confirmed_playing(monkeypatch):
    engine = make_engine(monkeypatch, initial_state=FakeState.Paused)
    engine._last_state = "paused"
    states = []
    engine.state_changed.connect(states.append)

    engine.toggle_play_pause()

    assert engine._last_state == "opening"
    assert engine.is_playing() is False
    assert states == ["opening"]

    engine.player.state = FakeState.Playing
    engine._on_poll()

    assert engine._last_state == "playing"
    assert engine.is_playing() is True
    assert states[-1] == "playing"


def test_opening_timeout_reports_error_instead_of_staying_playing(monkeypatch):
    engine = make_engine(monkeypatch)
    errors = []
    states = []
    engine.error_occurred.connect(errors.append)
    engine.state_changed.connect(states.append)
    engine.player.state = FakeState.Opening
    engine._last_state = "opening"
    engine._opening_started_at = 10.0
    engine._opening_timeout_seconds = 1.0
    monkeypatch.setattr("krai_player.core.engine.time.monotonic", lambda: 12.0)

    engine._on_poll()

    assert engine._last_state == "error"
    assert errors and "не перешёл к воспроизведению" in errors[0]
    assert states[-1] == "error"


def test_nothing_special_network_startup_timeout_is_reported(monkeypatch):
    engine = make_engine(monkeypatch)
    errors = []
    states = []
    engine.error_occurred.connect(errors.append)
    engine.state_changed.connect(states.append)
    engine.player.state = FakeState.NothingSpecial
    engine._last_state = "opening"
    engine._opening_started_at = 10.0
    engine._opening_timeout_seconds = 1.0
    monkeypatch.setattr("krai_player.core.engine.time.monotonic", lambda: 12.0)

    engine._on_poll()

    assert engine._last_state == "error"
    assert errors and "не перешёл к воспроизведению" in errors[0]
    assert states[-1] == "error"
