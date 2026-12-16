"""Import and classification smoke tests for the real application package."""
import main
from krai_player.core.metadata import AUDIO_EXTENSIONS, VIDEO_EXTENSIONS, classify_file
from krai_player.ui.main_window import KraiMainWindow


def test_application_entrypoint_exists():
    assert callable(main.main)


def test_real_player_window_class_is_importable():
    assert isinstance(KraiMainWindow, type)


def test_audio_and_video_extensions_are_classified_separately():
    assert ".mp3" in AUDIO_EXTENSIONS
    assert ".mkv" in VIDEO_EXTENSIONS
    assert classify_file("track.mp3") == "audio"
    assert classify_file("movie.mkv") == "video"
    assert classify_file("document.txt") is None


def test_legacy_root_imports_forward_to_canonical_package():
    import main_window
    import engine
    import database

    assert main_window.KraiMainWindow is KraiMainWindow
    assert engine.KraiPlaybackEngine.__module__ == "krai_player.core.engine"
    assert database.MediaDatabase.__module__ == "krai_player.core.database"
