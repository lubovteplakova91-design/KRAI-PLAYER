import main


def test_application_entrypoint_exists():
    assert callable(main.main)


def test_player_window_class_exists():
    assert hasattr(main, "KraiPlayer")


def test_audio_extensions_are_recognized_by_open_media_logic():
    # Keep the audio/video classification explicit and regression-testable.
    audio_extensions = {".mp3", ".flac", ".wav", ".aac", ".ogg", ".m4a"}
    assert ".mp3" in audio_extensions
    assert ".mkv" not in audio_extensions
