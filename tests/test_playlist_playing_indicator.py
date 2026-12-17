from types import SimpleNamespace

from PySide6.QtCore import Qt, QRect
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QApplication, QListWidget, QListWidgetItem, QStyleOptionViewItem

from krai_player.ui.main_window import KraiMainWindow, PlayingTrackIndicatorDelegate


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
    assert first.data(PlayingTrackIndicatorDelegate.PLAYING_ROLE) is True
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


def test_online_search_refresh_restores_marker_for_already_playing_stream():
    _app()
    results = QListWidget()
    status = SimpleNamespace(setText=lambda _text: None)
    track_data = {
        "provider": "Audius",
        "track_id": "current",
        "title": "Current track",
        "artist": "Artist",
        "duration_ms": 180000,
        "stream_url": "https://stream.example/current",
    }

    class FakeTrack:
        def as_dict(self):
            return dict(track_data)

    owner = SimpleNamespace(
        online_tracks=[],
        online_results_list=results,
        online_status_lbl=status,
        _shutdown_requested=False,
        engine=SimpleNamespace(current_path=track_data["stream_url"]),
    )
    owner._sync_online_list_current_track = (
        lambda: KraiMainWindow._sync_online_list_current_track(owner)
    )
    KraiMainWindow._on_online_results_ready(owner, [FakeTrack()], [])

    assert results.count() == 1
    assert results.item(0).background().color() == QColor("#344B5C")
    results.deleteLater()



def test_playing_marker_delegate_paints_white_bar_without_affecting_inactive_rows():
    app = _app()
    playlist = QListWidget()
    delegate = PlayingTrackIndicatorDelegate(playlist)
    playlist.setItemDelegate(delegate)
    item = QListWidgetItem("Playing track")
    item.setData(delegate.PLAYING_ROLE, True)
    playlist.addItem(item)

    option = QStyleOptionViewItem()
    option.initFrom(playlist)
    option.widget = playlist
    option.rect = QRect(0, 0, 180, 44)

    image = QImage(180, 44, QImage.Format_ARGB32)
    image.fill(QColor("#344B5C"))
    painter = QPainter(image)
    delegate.paint(painter, option, playlist.model().index(0, 0))
    painter.end()
    assert image.pixelColor(3, 22) == QColor("#FFFFFF")
    assert image.pixelColor(12, 22) != QColor("#FFFFFF")

    item.setData(delegate.PLAYING_ROLE, False)
    inactive = QImage(180, 44, QImage.Format_ARGB32)
    inactive.fill(QColor("#344B5C"))
    painter = QPainter(inactive)
    delegate.paint(painter, option, playlist.model().index(0, 0))
    painter.end()
    assert inactive.pixelColor(3, 22) != QColor("#FFFFFF")
    playlist.deleteLater()


def test_playing_marker_moves_to_the_next_track_after_switch():
    _app()
    playlist = QListWidget()
    first = QListWidgetItem("First")
    first.setData(Qt.UserRole, {"file_path": "C:/music/first.mp3"})
    second = QListWidgetItem("Second")
    second.setData(Qt.UserRole, {"file_path": "C:/music/second.mp3"})
    playlist.addItem(first)
    playlist.addItem(second)
    owner = SimpleNamespace(
        engine=SimpleNamespace(current_path="C:/music/first.mp3"),
        music_list=playlist,
    )

    KraiMainWindow._sync_music_list_current_track(owner)
    assert first.data(PlayingTrackIndicatorDelegate.PLAYING_ROLE) is True
    assert second.data(PlayingTrackIndicatorDelegate.PLAYING_ROLE) is False

    owner.engine.current_path = "C:/music/second.mp3"
    KraiMainWindow._sync_music_list_current_track(owner)
    assert first.data(PlayingTrackIndicatorDelegate.PLAYING_ROLE) is False
    assert first.background().color() == QColor(0, 0, 0, 0)
    assert second.data(PlayingTrackIndicatorDelegate.PLAYING_ROLE) is True
    assert second.background().color() == QColor("#344B5C")
    playlist.deleteLater()
