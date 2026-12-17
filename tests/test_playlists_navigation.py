"""Regression tests for the saved-playlist UI integration."""
from types import SimpleNamespace
import inspect

from PySide6.QtWidgets import QApplication, QLabel, QListWidget, QListWidgetItem

from krai_player.ui.main_window import KraiMainWindow


def _app():
    return QApplication.instance() or QApplication([])


class FakePlaylistDatabase:
    def __init__(self):
        self.playlists = [
            {"id": 1, "name": "First", "track_count": 1},
            {"id": 2, "name": "Second", "track_count": 2},
        ]

    def get_playlists(self):
        return list(self.playlists)

    def get_playlist_items(self, playlist_id):
        return [
            {"id": playlist_id * 10, "title": f"Track {playlist_id}", "artist": "Artist"}
        ]


def _playlist_window():
    window = SimpleNamespace(
        db=FakePlaylistDatabase(),
        playlists_list=QListWidget(),
        playlist_tracks_list=QListWidget(),
        pl_title_lbl=QLabel(),
    )
    window.on_playlist_selected = lambda current: KraiMainWindow.on_playlist_selected(
        window, current
    )
    return window


def test_main_navigation_has_exactly_six_tabs_in_required_order():
    build_source = inspect.getsource(KraiMainWindow._build_ui)
    switch_source = inspect.getsource(KraiMainWindow.switch_page)
    expected = [
        '("video", "🎬   Видео")',
        '("music", "🎵   Музыка")',
        '("online", "🌐   Онлайн музыка")',
        '("radio", "📻   Онлайн радио")',
        '("iptv", "📺   IPTV")',
        '("settings", "⚙   Настройки")',
    ]
    positions = [build_source.index(item) for item in expected]
    assert positions == sorted(positions)
    assert '"video": 0, "music": 1, "online": 2, "radio": 3, "iptv": 4, "settings": 5' in switch_source
    assert '"playlists":' not in switch_source


def test_saved_playlists_are_nested_inside_music_page_not_main_navigation():
    music_source = inspect.getsource(KraiMainWindow._build_music_page)
    build_source = inspect.getsource(KraiMainWindow._build_ui)
    assert 'tabs.addTab(self._build_playlists_page(), "Плейлисты")' in music_source
    assert "self.pages.addWidget(self._build_playlists_page())" not in build_source


def test_playlist_refresh_preserves_selection_and_reloads_track_details():
    _app()
    window = _playlist_window()

    KraiMainWindow._populate_playlists_list(window)
    assert window.playlists_list.count() == 2
    assert window.playlists_list.currentItem().data(256)["id"] == 1
    assert window.pl_title_lbl.text() == "Плейлист: First"
    assert window.playlist_tracks_list.count() == 1
    assert window.playlist_tracks_list.item(0).text() == "Track 1 — Artist"

    second = window.playlists_list.item(1)
    window.playlists_list.setCurrentItem(second)
    KraiMainWindow.on_playlist_selected(window, second)

    # Reordering the database result must not silently switch the user's
    # selected playlist during a library refresh.
    window.db.playlists.reverse()
    KraiMainWindow._populate_playlists_list(window)

    selected = window.playlists_list.currentItem()
    assert selected.data(256)["id"] == 2
    assert window.pl_title_lbl.text() == "Плейлист: Second"
    assert window.playlist_tracks_list.item(0).text() == "Track 2 — Artist"


def test_empty_playlist_list_clears_stale_track_details():
    _app()
    window = _playlist_window()
    KraiMainWindow._populate_playlists_list(window)

    window.db.playlists = []
    KraiMainWindow._populate_playlists_list(window)

    assert window.playlists_list.count() == 0
    assert window.playlist_tracks_list.count() == 0
    assert window.pl_title_lbl.text() == "Выберите плейлист"


def test_double_clicking_saved_playlist_track_uses_playlist_order_as_queue():
    _app()
    window = _playlist_window()
    first = {
        "id": 11, "file_path": "/music/first.mp3",
        "title": "First", "artist": "Artist", "media_type": "audio",
    }
    second = {
        "id": 12, "file_path": "/music/second.mp3",
        "title": "Second", "artist": "Artist", "media_type": "audio",
    }
    window.db.get_playlist_items = lambda playlist_id: [first, second]
    playlist = QListWidgetItem("First")
    playlist.setData(256, {"id": 1, "name": "First"})
    window.playlists_list.addItem(playlist)
    window.playlists_list.setCurrentItem(playlist)

    clicked = QListWidgetItem("Second — Artist")
    clicked.setData(256, second)
    calls = []
    window.play_media_item = lambda track, queue=None: calls.append((track, queue))

    KraiMainWindow.on_playlist_track_double_clicked(window, clicked)

    assert calls == [(second, [first, second])]
