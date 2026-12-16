import main
import main_window
from metadata import classify_file


def test_application_entrypoint_exists():
    assert callable(main.main)


def test_player_window_class_exists():
    assert callable(main_window.KraiMainWindow)


def test_media_file_classification_uses_application_logic():
    assert classify_file("track.mp3") == "audio"
    assert classify_file("track.flac") == "audio"
    assert classify_file("movie.mkv") == "video"
    assert classify_file("document.txt") is None


def test_all_thirteen_builtin_equalizer_presets_exist():
    from engine import EQ_PRESETS
    expected = {
        "Flat", "Bass", "Rock", "Pop", "Jazz", "Classical", "Electronic",
        "Hip-Hop", "R&B", "Vocal", "Dance", "Reggae", "Podcast",
    }
    assert set(EQ_PRESETS) == expected
    assert all(len(bands) == 10 for _, bands in EQ_PRESETS.values())
