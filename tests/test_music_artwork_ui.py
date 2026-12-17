"""Music row artwork, geometry and safe fallback presentation tests."""
import inspect
from types import SimpleNamespace

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QLineEdit, QListWidget

from krai_player.ui.main_window import KraiMainWindow


def _app():
    return QApplication.instance() or QApplication([])


def test_music_artwork_uses_62px_icon_and_84px_rows_with_krai_fallback(tmp_path):
    app = _app()
    logo = tmp_path / "krai-logo.png"
    pixmap = QPixmap(120, 60)
    pixmap.fill()
    assert pixmap.save(str(logo), "PNG")

    playlist = QListWidget()
    playlist.setIconSize(QSize(62, 62))
    owner = SimpleNamespace(
        search_input=QLineEdit(),
        sort_combo=SimpleNamespace(currentData=lambda: "added_at_desc"),
        music_list=playlist,
        _music_playlist_items=[{
            "file_path": str(tmp_path / "track.mp3"),
            "title": "Track",
            "artist": "Artist",
            "album": "Album",
            "duration_ms": 60000,
            "poster_path": "",
        }],
        logo_path=str(logo),
        _sync_music_list_current_track=lambda: None,
        engine=SimpleNamespace(current_path=""),
    )

    KraiMainWindow._populate_music_list(owner)

    assert playlist.iconSize() == QSize(62, 62)
    assert playlist.count() == 1
    row = playlist.item(0)
    assert row.sizeHint().height() == 84
    assert not row.icon().isNull()
    assert row.data(256)["title"] == "Track"
    assert "Track" in row.text()
    assert "Artist" in row.text()
    assert "Album" in row.text()
    assert "01:00" in row.text()
    playlist.deleteLater()


def test_music_icon_rendering_preserves_wide_artwork_aspect_ratio(tmp_path):
    _app()
    source = tmp_path / "wide-cover.png"
    pixmap = QPixmap(120, 60)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.fillRect(0, 0, 120, 60, QColor("#ff0000"))
    painter.end()
    assert pixmap.save(str(source), "PNG")

    rendered = QIcon(str(source)).pixmap(QSize(62, 62))
    image = rendered.toImage()
    visible = [
        (x, y)
        for y in range(image.height())
        for x in range(image.width())
        if image.pixelColor(x, y).alpha() > 0
    ]
    assert visible
    width = max(x for x, _ in visible) - min(x for x, _ in visible) + 1
    height = max(y for _, y in visible) - min(y for _, y in visible) + 1
    assert width / height == 2.0
