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
