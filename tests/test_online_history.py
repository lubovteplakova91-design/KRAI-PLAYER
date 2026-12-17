from types import SimpleNamespace

from krai_player.core.database import MediaDatabase
from krai_player.ui.main_window import KraiMainWindow


class FakeLabel:
    def setProperty(self, *_args):
        pass

    def setToolTip(self, *_args):
        pass

    def setText(self, *_args):
        pass


def test_online_play_history_persists_metadata_without_expiring_stream_url(tmp_path):
    db = MediaDatabase(str(tmp_path / "library.sqlite3"))
    track = {
        "provider": "Audius",
        "track_id": "track-42",
        "title": "A real song",
        "artist": "Artist",
        "duration_ms": 123000,
        "artwork_url": "https://img.example/cover.jpg",
        "source_url": "https://audius.co/artist/track-42",
        "license_url": "https://creativecommons.org/licenses/by/4.0/",
        "attribution": "Artist — A real song · Audius",
        "stream_url": "https://temporary.example/signed-stream?token=secret",
    }

    db.mark_online_played(track)
    db.mark_online_played(track)
    history = db.get_online_play_history()

    assert len(history) == 2
    assert history[0]["provider"] == "Audius"
    assert history[0]["track_id"] == "track-42"
    assert history[0]["title"] == "A real song"
    assert history[0]["duration_ms"] == 123000
    assert "stream_url" not in history[0]
    assert "secret" not in str(history)
    db.conn.close()


def test_media_loaded_event_records_online_history_after_libvlc_accepts_track():
    recorded = []
    host = SimpleNamespace(
        _last_auto_advanced_path="previous",
        now_title_lbl=FakeLabel(),
        now_sub_lbl=FakeLabel(),
        _refresh_transport_text_elision=lambda: None,
        video_meta_lbl=FakeLabel(),
        _show_remaining_time=False,
        cur_time_lbl=FakeLabel(),
        _current_page_key="online",
        video_seek_slider=None,
        tot_time_lbl=FakeLabel(),
        fullscreen_cur_time_lbl=None,
        music_title_lbl=FakeLabel(),
        music_artist_lbl=FakeLabel(),
        _sync_music_list_current_track=lambda: None,
        _sync_online_list_current_track=lambda: None,
        _crossfade_starting=True,
        db=SimpleNamespace(mark_online_played=lambda info: recorded.append(dict(info))),
        _visualizer_fullscreen_window=None,
    )
    info = {
        "provider": "Internet Archive",
        "track_id": "archive-1",
        "title": "Archive track",
        "artist": "Archive artist",
        "duration_ms": 42000,
        "media_type": "audio",
        "is_online": True,
    }

    KraiMainWindow.on_engine_media_loaded(host, info)

    assert recorded == [info]
    assert host._last_auto_advanced_path is None
    assert host._crossfade_starting is False


def test_online_play_history_does_not_persist_soundcloud_user_content(tmp_path):
    db = MediaDatabase(str(tmp_path / "library.sqlite3"))
    db.mark_online_played({
        "provider": "SoundCloud",
        "track_id": "soundcloud:tracks:123",
        "title": "Uploader content",
        "artist": "Uploader",
    })
    assert db.get_online_play_history() == []
    db.conn.close()
