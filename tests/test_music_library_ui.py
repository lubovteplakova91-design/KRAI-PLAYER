"""Local music import, Explorer drop and non-destructive playlist tests."""
from types import SimpleNamespace
import os

from PySide6.QtWidgets import QApplication, QLabel, QListWidget

from krai_player.core.database import MediaDatabase
from krai_player.ui.main_window import KraiMainWindow, MusicPlaylistWidget


def _app():
    return QApplication.instance() or QApplication([])


def test_music_playlist_drop_event_emits_only_local_file_and_folder_paths():
    _app()
    widget = MusicPlaylistWidget()
    received = []
    widget.paths_dropped.connect(received.append)

    class Url:
        def __init__(self, path, local=True):
            self.path = path
            self.local = local

        def isLocalFile(self):
            return self.local

        def toLocalFile(self):
            return self.path

    class Mime:
        def hasUrls(self):
            return True

        def urls(self):
            return [Url(r"C:\\Music\\track.mp3"), Url("https://example.test/track", local=False), Url(r"C:\\Music\\Album")]

    class Drop:
        def __init__(self):
            self.accepted = False
            self.ignored = False

        def mimeData(self):
            return Mime()

        def acceptProposedAction(self):
            self.accepted = True

        def ignore(self):
            self.ignored = True

    event = Drop()
    widget.dropEvent(event)

    assert event.accepted is True
    assert event.ignored is False
    assert received == [[r"C:\\Music\\track.mp3", r"C:\\Music\\Album"]]
    widget.deleteLater()


def test_adding_files_and_recursive_folder_deduplicates_playlist_entries(
    tmp_path, monkeypatch
):
    _app()
    db = MediaDatabase(str(tmp_path / "library.sqlite3"))
    root = tmp_path / "Music"
    nested = root / "Albums" / "Nested"
    nested.mkdir(parents=True)
    first = root / "single.mp3"
    second = nested / "second.flac"
    ignored = nested / "notes.txt"
    first.write_bytes(b"invalid-but-readable-placeholder")
    second.write_bytes(b"invalid-but-readable-placeholder")
    ignored.write_text("not audio", encoding="utf-8")
    monkeypatch.setattr("krai_player.ui.main_window.NeonToast", lambda *a, **k: None)

    host = SimpleNamespace(
        _music_playlist_items=None,
        db=db,
        refresh_all_views=lambda: None,
    )
    KraiMainWindow.add_music_paths_to_playlist(host, [str(first), str(root)])

    paths = [item["file_path"] for item in host._music_playlist_items]
    assert len(paths) == 2
    assert len(set(paths)) == 2
    assert str(first) in paths
    assert str(second) in paths
    assert db.count_media("audio") == 2
    assert host._music_playlist_items[0]["_music_group_path"] == os.path.normcase(os.path.abspath(str(root)))
    db.conn.close()


def test_clearing_current_music_playlist_keeps_library_files_and_database_rows(
    tmp_path, monkeypatch
):
    _app()
    db = MediaDatabase(str(tmp_path / "library.sqlite3"))
    music_file = tmp_path / "keep.mp3"
    music_file.write_bytes(b"still-on-disk")
    item_id = db.upsert_media({
        "file_path": str(music_file), "media_type": "audio", "title": "Keep",
        "artist": "Artist", "album": "Album", "duration_ms": 10000,
        "file_size": music_file.stat().st_size, "modified_at_ns": music_file.stat().st_mtime_ns,
        "poster_path": "",
    })
    monkeypatch.setattr("krai_player.ui.main_window.NeonToast", lambda *a, **k: None)
    widget = QListWidget()
    widget.addItem("Keep")
    host = SimpleNamespace(
        _music_playlist_items=[{"file_path": str(music_file)}],
        play_queue=[{"file_path": str(music_file)}],
        queue_index=0,
        engine=SimpleNamespace(current_media_info={"media_type": "audio"}),
        music_list=widget,
        music_title_lbl=QLabel(),
        music_artist_lbl=QLabel(),
    )

    KraiMainWindow.clear_music_playlist(host)

    assert host.music_list.count() == 0
    assert host.play_queue == []
    assert host.queue_index == -1
    assert host._music_playlist_items == []
    assert music_file.is_file()
    assert db.count_media("audio") == 1
    assert db.get_media_by_id(item_id)["title"] == "Keep"
    db.conn.close()
    widget.deleteLater()
