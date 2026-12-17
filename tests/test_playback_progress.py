from types import SimpleNamespace

from krai_player.core.database import MediaDatabase
from krai_player.ui.main_window import KraiMainWindow


def _add_media(db, path):
    db.upsert_media({
        "file_path": path,
        "media_type": "audio",
        "title": "Resume sample",
        "artist": "Artist",
        "album": "Album",
        "duration_ms": 180000,
        "resolution": "",
        "codec": "MP3",
        "bitrate": 320,
        "file_size": 1024,
        "modified_at_ns": 1,
        "poster_path": "",
    })


def test_local_playback_position_is_saved_and_near_end_resets(tmp_path):
    db = MediaDatabase(str(tmp_path / "library.sqlite3"))
    path = str(tmp_path / "resume.mp3")
    _add_media(db, path)
    host = SimpleNamespace(
        engine=SimpleNamespace(
            current_path=path,
            current_media_info={"media_type": "audio", "is_online": False},
            get_position_ms=lambda: 42000,
            get_duration_ms=lambda: 180000,
        ),
        db=db,
        _last_saved_pos=None,
    )

    KraiMainWindow.save_current_progress(host)
    assert db.get_media_by_path(path)["last_position_ms"] == 42000
    assert host._last_saved_pos == 42000

    db.update_playback_progress(path, 179000, 180000)
    assert db.get_media_by_path(path)["last_position_ms"] == 0
    db.conn.close()


def test_online_stream_position_is_not_persisted_as_a_local_file(tmp_path):
    updates = []
    host = SimpleNamespace(
        engine=SimpleNamespace(
            current_path="https://stream.example/live",
            current_media_info={"media_type": "audio", "is_online": True},
            get_position_ms=lambda: 42000,
            get_duration_ms=lambda: 180000,
        ),
        db=SimpleNamespace(update_playback_progress=lambda *args: updates.append(args)),
        _last_saved_pos=None,
    )

    KraiMainWindow.save_current_progress(host)

    assert updates == []
    assert host._last_saved_pos is None
