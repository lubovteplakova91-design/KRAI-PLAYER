from types import SimpleNamespace

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication, QListWidget, QListWidgetItem

from krai_player.ui.main_window import KraiMainWindow


def _app():
    app = QApplication.instance()
    return app or QApplication([])


def test_playing_marker_does_not_replace_manual_music_selection(tmp_path):
    _app()
    playlist = QListWidget()
    first_path = str(tmp_path / "first.mp3")
    second_path = str(tmp_path / "second.mp3")
    first = QListWidgetItem("First")
    first.setData(Qt.UserRole, {"file_path": first_path})
    second = QListWidgetItem("Second")
    second.setData(Qt.UserRole, {"file_path": second_path})
    playlist.addItem(first)
    playlist.addItem(second)
    playlist.setCurrentItem(second)

    owner = SimpleNamespace(
        engine=SimpleNamespace(current_path=first_path),
        music_list=playlist,
    )
    KraiMainWindow._sync_music_list_current_track(owner)

    assert playlist.currentItem() is second
    assert first.background().color() == QColor("#344B5C")
    assert second.background().color() == QColor(0, 0, 0, 0)
    playlist.deleteLater()


def test_online_playing_marker_tracks_active_stream_without_changing_selection():
    _app()
    results = QListWidget()
    first = QListWidgetItem("Audius — first")
    first.setData(Qt.UserRole, {
        "provider": "Audius", "track_id": "1",
        "stream_url": "https://stream.example/first",
    })
    second = QListWidgetItem("Internet Archive — second")
    second.setData(Qt.UserRole, {
        "provider": "Internet Archive", "track_id": "2",
        "stream_url": "https://stream.example/second",
    })
    results.addItem(first)
    results.addItem(second)
    results.setCurrentItem(first)

    owner = SimpleNamespace(
        engine=SimpleNamespace(current_path="https://stream.example/second"),
        online_results_list=results,
    )
    KraiMainWindow._sync_online_list_current_track(owner)

    assert results.currentItem() is first
    assert first.background().color() == QColor(0, 0, 0, 0)
    assert second.background().color() == QColor("#344B5C")
    results.deleteLater()
