"""Playback-counter regression tests."""
import inspect

from krai_player.core.database import MediaDatabase
from krai_player.ui.main_window import KraiMainWindow


def test_mark_played_increments_counter_and_timestamp(tmp_path):
    database = MediaDatabase(str(tmp_path / "library.sqlite3"))
    media_path = str(tmp_path / "sample.mp3")
    database.upsert_media({
        "file_path": media_path,
        "media_type": "audio",
        "title": "Sample",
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

    database.mark_played(media_path)
    item = database.get_media_by_path(media_path)
    assert item["play_count"] == 1
    assert item["last_played_at"] > 0
    database.conn.close()


def test_local_playback_path_records_a_play():
    source = inspect.getsource(KraiMainWindow.play_media_item)
    assert "self.db.mark_played(target_path)" in source
