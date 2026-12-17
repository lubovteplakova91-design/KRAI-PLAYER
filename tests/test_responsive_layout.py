"""Responsive Qt layout regression coverage for common Windows display modes."""
import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QBoxLayout

from krai_player.ui.main_window import (
    KraiMainWindow,
    _music_splitter_orientation,
    _format_audio_stats,
    _video_actions_direction,
)


DISPLAY_WIDTHS = (1280, 1366, 1600, 1920, 2560)
DPI_FACTORS = (1.0, 1.25, 1.5)


def test_music_layout_switches_to_stacked_panels_before_columns_get_cramped():
    for width in DISPLAY_WIDTHS:
        for scale in DPI_FACTORS:
            logical_width = round(width / scale)
            # Approximate the space available to the page after the responsive
            # navigation rail and the two page margins.
            page_width = max(0, logical_width - 245 - 40)
            expected = Qt.Vertical if page_width < 900 else Qt.Horizontal
            assert _music_splitter_orientation(page_width) == expected, (
                f"{width}px at {scale:.0%} DPI produced {page_width}px "
                "of page width"
            )


def test_music_page_uses_splitter_and_scroll_area_instead_of_fixed_columns():
    source = __import__("inspect").getsource(KraiMainWindow._build_music_content_page)
    assert "QScrollArea()" in source
    assert "QSplitter(Qt.Horizontal)" in source
    assert "setFixedWidth" not in source
    assert "setMinimumWidth(340)" in source
    assert "setMinimumWidth(260)" in source


def test_equalizer_controls_are_reflowed_and_keep_all_ten_bands():
    source = __import__("inspect").getsource(KraiMainWindow._build_music_content_page)
    assert 'QLabel("Эквалайзер (10 полос)")' in source
    assert 'QPushButton("Сохранить пресет")' in source
    assert 'QPushButton("Удалить пресет")' in source
    assert '["60", "170", "310", "600", "1K", "3K", "6K", "12K", "14K", "16K"]' in source
    assert "self.eq_preamp_slider" in source
    assert "preset_actions.addWidget(save_eq_preset_btn, 1)" in source
    assert "preset_actions.addWidget(delete_eq_preset_btn, 1)" in source


def test_settings_page_is_scrollable_on_short_windows():
    source = __import__("inspect").getsource(KraiMainWindow._build_settings_page)
    assert "QScrollArea()" in source
    assert "page.setWidgetResizable(True)" in source


def test_qt_uses_requested_windows_dpi_scale_factor():
    app = QApplication.instance() or QApplication([])
    screen = app.primaryScreen()
    if screen is None:
        return
    configured_scale = os.environ.get("QT_SCALE_FACTOR")
    if not configured_scale:
        return
    expected = float(configured_scale)
    assert abs(float(screen.devicePixelRatio()) - expected) < 0.05


def test_numeric_audio_statistics_are_shown_when_metadata_exists():
    assert _format_audio_stats({
        "media_type": "audio", "artist": "Artist", "codec": "mp3", "bitrate": 320
    }) == "Artist · MP3 · 320 кбит/с"
    assert _format_audio_stats({
        "media_type": "audio", "artist": "Artist", "codec": "flac", "bitrate": 0
    }) == "Artist · FLAC"
    assert _format_audio_stats({
        "media_type": "video", "artist": "Audio track", "codec": "aac", "bitrate": 256
    }) == "Audio track"


def test_video_library_actions_stack_before_they_can_overlap():
    assert _video_actions_direction(379) == QBoxLayout.TopToBottom
    assert _video_actions_direction(380) == QBoxLayout.LeftToRight
    assert _video_actions_direction(520) == QBoxLayout.LeftToRight


def test_windowed_transport_places_seek_bar_on_own_full_width_row():
    import inspect
    from krai_player.ui.main_window import KraiMainWindow

    source = inspect.getsource(KraiMainWindow._build_transport_bar)
    assert "tl = QVBoxLayout(self.transport_bar)" in source
    assert "transport_header.addLayout(mid, 2)" in source
    assert "tl.addLayout(transport_header)" in source
    assert "tl.addLayout(seek)" in source
    assert "self.cur_time_lbl.setMinimumWidth(68)" in source
    assert "self.tot_time_lbl.setMinimumWidth(68)" in source
    assert "self.seek_slider.setMinimumWidth(100)" in source
    assert "mid.addLayout(seek)" not in source


def test_position_updates_drive_windowed_seek_slider_and_elapsed_labels():
    from types import SimpleNamespace
    from krai_player.ui.main_window import KraiMainWindow

    class Label:
        def __init__(self):
            self.text = ""
        def setText(self, value):
            self.text = value

    class Slider:
        def __init__(self):
            self.value = None
        def setValue(self, value):
            self.value = value

    class Database:
        def get_setting(self, key, default=None):
            return "0"

    window = SimpleNamespace(
        _is_seeking=False,
        seek_slider=Slider(),
        cur_time_lbl=Label(),
        tot_time_lbl=Label(),
        _show_remaining_time=False,
        _ab_repeat_a_ms=None,
        _ab_repeat_b_ms=None,
        _ab_repeat_seek_in_progress=False,
        fullscreen_cur_time_lbl=None,
        _crossfade_starting=False,
        _last_saved_pos=65000,
        engine=SimpleNamespace(
            current_media_info={"media_type": "audio"},
            crossfade_active=False,
            current_path=None,
        ),
        db=Database(),
        repeat_mode="off",
        shuffle_enabled=False,
        play_queue=[],
        queue_index=0,
    )
    KraiMainWindow.on_engine_position_changed(window, 65000, 180000)
    assert window.seek_slider.value == 361
    assert window.cur_time_lbl.text == "01:05"
    assert window.tot_time_lbl.text == "03:00"
