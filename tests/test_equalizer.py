from krai_player.core.engine import EQ_PRESETS


EXPECTED_PRESETS = [
    "Flat", "Bass", "Rock", "Pop", "Jazz", "Classical", "Electronic",
    "Hip-Hop", "R&B", "Vocal", "Dance", "Reggae", "Podcast",
]


def test_all_thirteen_required_equalizer_presets_exist():
    assert list(EQ_PRESETS) == EXPECTED_PRESETS


def test_each_builtin_preset_has_ten_valid_bands_and_bounded_preamp():
    for name, (preamp, bands) in EQ_PRESETS.items():
        assert -20.0 <= preamp <= 20.0, name
        assert len(bands) == 10, name
        assert all(-20.0 <= band <= 20.0 for band in bands), name


class FakeEqualizerPlayer:
    def __init__(self, result=0):
        self.result = result
        self.applied = []

    def set_equalizer(self, equalizer):
        self.applied.append(equalizer)
        return self.result


class FakeEqualizerVlc:
    def __init__(self):
        self.preamp = []
        self.bands = []

    def libvlc_audio_equalizer_set_preamp(self, equalizer, value):
        self.preamp.append((equalizer, value))

    def libvlc_audio_equalizer_set_amp_at_index(self, equalizer, value, index):
        self.bands.append((equalizer, value, index))


def make_equalizer_engine(monkeypatch, player_result=0):
    from krai_player.core.engine import KraiPlaybackEngine

    monkeypatch.setattr(KraiPlaybackEngine, "_init_vlc", lambda self: None)
    engine = KraiPlaybackEngine()
    engine.poll_timer.stop()
    engine.vlc = FakeEqualizerVlc()
    engine.player = FakeEqualizerPlayer(player_result)
    engine.equalizer = object()
    return engine


def test_equalizer_applies_preamp_and_all_ten_bands(monkeypatch):
    engine = make_equalizer_engine(monkeypatch)
    errors = []
    engine.error_occurred.connect(errors.append)

    assert engine.set_equalizer(3.5, list(range(-5, 5)))
    assert engine.vlc.preamp == [(engine.equalizer, 3.5)]
    assert len(engine.vlc.bands) == 10
    assert engine.player.applied == [engine.equalizer]
    assert errors == []


def test_equalizer_reports_libvlc_rejection_instead_of_silently_ignoring(monkeypatch):
    engine = make_equalizer_engine(monkeypatch, player_result=-1)
    errors = []
    engine.error_occurred.connect(errors.append)

    assert not engine.set_equalizer(0.0, [0.0] * 10)
    assert len(errors) == 1
    assert "эквалайзер" in errors[0].lower()
