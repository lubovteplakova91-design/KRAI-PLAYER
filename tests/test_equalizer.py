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
