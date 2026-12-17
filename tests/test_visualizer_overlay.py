from PySide6.QtWidgets import QApplication

from krai_player.ui.main_window import FullscreenWindow


def test_visualizer_overlay_is_title_only_and_top_right():
    app = QApplication.instance() or QApplication([])
    window = FullscreenWindow(lambda: None, show_now_playing=True)
    window.resize(1280, 720)
    window.set_now_playing("A very long example title " * 12)
    app.processEvents()

    overlay = window._now_playing_overlay
    assert not hasattr(window, "_now_playing_artist")
    assert overlay.y() == 24
    assert overlay.x() + overlay.width() == window.width() - 32
    assert overlay.height() >= 30

    window.close()
