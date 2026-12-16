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

def test_sqlite_library_settings_media_and_playlist_roundtrip(tmp_path):
    from database import MediaDatabase

    db = MediaDatabase(str(tmp_path / "library.db"))
    try:
        assert db.get_setting("volume") == "80"
        db.set_setting("volume", "63")
        assert db.get_setting("volume") == "63"

        media_id = db.upsert_media({
            "file_path": str(tmp_path / "track.mp3"),
            "media_type": "audio",
            "title": "Test Track",
            "artist": "Test Artist",
            "album": "Test Album",
            "duration_ms": 125000,
            "file_size": 1024,
        })
        assert db.count_media("audio") == 1
        assert db.get_media_by_id(media_id)["title"] == "Test Track"

        playlist_id = db.create_playlist("Favorites")
        db.add_to_playlist(playlist_id, media_id)
        items = db.get_playlist_items(playlist_id)
        assert len(items) == 1
        assert items[0]["id"] == media_id

        db.update_playback_progress(str(tmp_path / "track.mp3"), 42000, 125000)
        assert db.get_media_by_id(media_id)["last_position_ms"] == 42000
    finally:
        db.conn.close()


def test_database_resets_resume_position_near_track_end(tmp_path):
    from database import MediaDatabase

    db = MediaDatabase(str(tmp_path / "resume.db"))
    try:
        path = str(tmp_path / "track.mp3")
        media_id = db.upsert_media({
            "file_path": path,
            "media_type": "audio",
            "title": "Resume Test",
            "duration_ms": 60000,
        })
        db.update_playback_progress(path, 58000, 60000)
        assert db.get_media_by_id(media_id)["last_position_ms"] == 0
    finally:
        db.conn.close()


def test_media_classifier_rejects_subtitles_and_unknown_files():
    from metadata import classify_file

    assert classify_file("captions.srt") is None
    assert classify_file("archive.zip") is None
    assert classify_file("clip.webm") == "video"
    assert classify_file("song.opus") == "audio"
