"""Online Radio visual, contrast, icon and responsive-layout regressions."""
from __future__ import annotations

import os
import re
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QFontMetrics
from PySide6.QtWidgets import QApplication, QListWidgetItem

from krai_player.ui.main_window import KraiMainWindow, _radio_station_row_text
from krai_player.ui.theme import PALETTE_OPTIONS, build_theme_qss
from krai_player.ui.widgets import make_premium_icon


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


class _EmptyRadioLibrary:
    def favorites(self):
        return []

    def history(self):
        return []

    def is_favorite(self, _station_uuid):
        return False

    def clear_history(self):
        return 0


class _RadioPageHarness:
    _refresh_radio_library_lists = KraiMainWindow._refresh_radio_library_lists
    _on_radio_selection_changed = KraiMainWindow._on_radio_selection_changed
    _selected_radio_station = KraiMainWindow._selected_radio_station
    _radio_current_list = KraiMainWindow._radio_current_list
    _set_radio_playing_state = KraiMainWindow._set_radio_playing_state

    def __init__(self):
        self.radio_library = _EmptyRadioLibrary()

    def start_radio_search(self):
        pass

    def play_selected_radio_station(self):
        pass

    def _play_radio_library_item(self, _item):
        pass

    def toggle_radio_favorite(self):
        pass

    def remove_selected_radio_favorite(self):
        pass

    def open_selected_radio_homepage(self):
        pass

    def check_radio_connection(self):
        pass

    def clear_radio_history(self):
        pass

    def handle_media_key(self, command):
        self.last_media_command = command


def _luminance(value: str) -> float:
    channels = [int(value[index:index + 2], 16) / 255.0 for index in (1, 3, 5)]
    linear = [
        channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4
        for channel in channels
    ]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def _contrast(first: str, second: str) -> float:
    light, dark = sorted((_luminance(first), _luminance(second)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


def test_radio_text_and_disabled_button_tokens_keep_readable_contrast():
    pairs = (
        ("#F5F8FA", "#232C36"),
        ("#F5F8FA", "#1B2027"),
        ("#BFC9D1", "#1B2027"),
        ("#D7E0E7", "#1B2027"),
        ("#BFC9D1", "#11171D"),
        ("#151B21", "#E5EBF0"),
        ("#151B21", "#AEBBC6"),
        ("#C5CFD8", "#2D363F"),
    )
    assert all(_contrast(foreground, background) >= 4.5 for foreground, background in pairs)




def test_all_supported_palettes_keep_radio_text_and_selected_rows_contrast_safe():
    for _label, palette in PALETTE_OPTIONS:
        stylesheet = build_theme_qss(palette)

        page_rule = stylesheet.split("QWidget#OnlineRadioPage {", 1)[1]
        page_background = re.search(
            r"background:\s*(#[0-9A-Fa-f]{6})", page_rule
        )
        assert page_background is not None, palette
        surface = page_background.group(1)
        for foreground in ("#F5F8FA", "#BFC9D1", "#D7E0E7"):
            assert _contrast(foreground, surface) >= 4.5, (palette, foreground, surface)

        selected_rule = stylesheet.split(
            "QListWidget#RadioStationResults::item:selected", 1
        )[1]
        selected_background = re.search(
            r"background:\s*(#[0-9A-Fa-f]{6})", selected_rule
        )
        assert selected_background is not None, palette
        assert _contrast("#151B21", selected_background.group(1)) >= 4.5, palette


def test_all_supported_palettes_include_explicit_radio_tab_and_state_styles():
    required = (
        "QWidget#OnlineRadioPage",
        "QTabWidget#RadioLibraryTabs::pane",
        "QTabWidget#RadioLibraryTabs QTabBar::tab:hover",
        "QTabWidget#RadioLibraryTabs QTabBar::tab:selected",
        "QTabWidget#RadioLibraryTabs QTabBar::tab:disabled",
        "QLabel#RadioNowPlaying",
        "QLabel#RadioNowPlaying[playing=\"true\"]",
        "QListWidget#RadioStationResults::item:selected",
        "QListWidget#RadioFavoritesList::item:selected",
        "QListWidget#RadioHistoryList::item:selected",
        "QLabel#RadioStatusLabel",
        "QLabel#RadioDetailsLabel",
        "QPushButton#RadioPlayButton:disabled",
        "QPushButton#RadioStopButton:disabled",
        "QPushButton#RadioPlayButton[playing=\"true\"]:disabled",
        "QPushButton:hover",
        "QPushButton:pressed",
        "QPushButton:disabled",
        "QLineEdit#RadioNameSearch",
        "QLineEdit#RadioNameSearch::placeholder",
    )
    for _label, palette in PALETTE_OPTIONS:
        stylesheet = build_theme_qss(palette)
        assert all(selector in stylesheet for selector in required)
        assert "QPushButton#RadioFavoriteButton:disabled" in stylesheet
        assert "QPushButton#RadioClearHistoryButton:disabled" in stylesheet
        assert "QWidget#OnlineRadioPage {\n    background: " in stylesheet


@pytest.mark.parametrize(
    "icon_name",
    ("search", "play", "stop", "favorite", "favorite-active", "trash", "open", "refresh"),
)
def test_radio_action_icons_render_non_empty_pixels(qapp, icon_name):
    icon = make_premium_icon(icon_name)
    assert not icon.isNull()
    pixmap = icon.pixmap(QSize(24, 24))
    assert not pixmap.isNull()
    image = pixmap.toImage()
    visible_pixels = sum(
        1
        for y in range(image.height())
        for x in range(image.width())
        if image.pixelColor(x, y).alpha() > 0
    )
    assert visible_pixels >= 8




def test_qt_offscreen_theme_font_contains_cyrillic_glyphs(qapp):
    if os.name != "nt":
        pytest.skip("This is a Windows offscreen font deployment check")
    families = {family.casefold() for family in QFontDatabase.families()}
    assert "segoe ui" in families
    metrics = QFontMetrics(QFont("Segoe UI", 13))
    assert metrics.inFontUcs4(ord("Р"))
    assert metrics.inFontUcs4(ord("я"))


def test_radio_station_rows_separate_title_from_directory_metadata():
    label = _radio_station_row_text({
        "title": "North Sea Jazz",
        "country": "Norway",
        "state": "Oslo",
        "language": "Norwegian",
        "tags": "jazz, soul",
    })
    title, details = label.splitlines()
    assert title == "North Sea Jazz"
    assert all(value in details for value in ("Norway", "Oslo", "Norwegian", "jazz"))
    assert len(details) <= 150


def test_actual_radio_page_builds_visible_non_overlapping_controls_at_responsive_widths(qapp):
    screenshot_dir = os.environ.get("KRAI_RADIO_SCREENSHOT_DIR")
    screenshot_root = Path(screenshot_dir) if screenshot_dir else None
    if screenshot_root is not None:
        screenshot_root.mkdir(parents=True, exist_ok=True)

    for width in (680, 820, 1120):
        host = _RadioPageHarness()
        page = KraiMainWindow._build_radio_page(host)
        page.setStyleSheet(build_theme_qss("silver", "diagonal"))
        page.resize(width, 720)
        page.show()
        qapp.processEvents()

        assert host.radio_tabs.count() == 3
        assert host.radio_now_playing_lbl.property("playing") is False
        host._set_radio_playing_state(True)
        assert host.radio_now_playing_lbl.property("playing") is True
        host._set_radio_playing_state(False)
        assert host.radio_now_playing_lbl.property("playing") is False
        assert host.radio_tabs.tabText(0) == "Поиск"
        assert host.radio_tabs.tabText(1) == "Избранное"
        assert host.radio_tabs.tabText(2) == "История"
        assert host.radio_results_list.wordWrap()
        assert host.radio_favorites_list.wordWrap()
        assert host.radio_history_list.wordWrap()
        assert host.radio_results_list.horizontalScrollBarPolicy() == Qt.ScrollBarAlwaysOff
        assert "QLineEdit#RadioNameSearch::placeholder" in page.styleSheet()

        station = {
            "station_uuid": "00000000-0000-4000-8000-000000000001",
            "title": "North Sea Jazz",
            "country": "Norway",
            "state": "Oslo",
            "language": "Norwegian",
            "tags": "jazz, soul",
            "codec": "MP3",
            "bitrate": 128,
            "stream_url": "https://radio.example/live",
            "source_url": "https://radio.example",
        }
        host.current_radio_station = station
        station_label = _radio_station_row_text(station)
        station_item = QListWidgetItem(station_label)
        station_item.setToolTip(station_label.replace("\\n", "  ·  "))
        station_item.setSizeHint(QSize(0, 68))
        station_item.setData(Qt.UserRole, station)
        host.radio_results_list.addItem(station_item)
        host.radio_results_list.setCurrentItem(station_item)
        host._on_radio_selection_changed()
        if screenshot_root is not None:
            qapp.processEvents()
            assert page.grab().save(str(screenshot_root / f"radio-selected-{width}.png"))
        host._set_radio_playing_state(True)
        assert host.radio_stop_button.isEnabled()
        host.radio_now_playing_lbl.setText("Сейчас играет: North Sea Jazz")
        host.radio_status_lbl.setText("В эфире: North Sea Jazz")
        qapp.processEvents()
        if screenshot_root is not None:
            assert page.grab().save(str(screenshot_root / f"radio-playing-{width}.png"))
        assert host.radio_play_button.text() == "В эфире"
        assert not host.radio_play_button.isEnabled()

        # Selecting another result must not hide Stop for the active radio stream.
        other_station = dict(
            station,
            station_uuid="00000000-0000-4000-8000-000000000002",
            title="Oslo Jazz FM",
        )
        other_item = QListWidgetItem("Oslo Jazz FM")
        other_item.setData(Qt.UserRole, other_station)
        host.radio_results_list.addItem(other_item)
        host.radio_results_list.setCurrentItem(other_item)
        host._on_radio_selection_changed()
        assert host.radio_stop_button.isEnabled()
        assert host.radio_play_button.text() == "Слушать"
        host.radio_stop_button.click()
        assert host.last_media_command == "stop"
        host._set_radio_playing_state(False)
        assert not host.radio_stop_button.isEnabled()
        assert host.radio_play_button.text() == "Слушать"
        assert host.radio_play_button.isEnabled()

        icon_buttons = (
            host.radio_check_button,
            host.radio_search_button,
            host.radio_play_button,
            host.radio_favorite_button,
            host.radio_remove_favorite_button,
            host.radio_open_button,
            host.radio_clear_history_button,
            host.radio_stop_button,
        )
        for button in icon_buttons:
            assert not button.icon().isNull()
            assert button.iconSize() == QSize(18, 18)

        visible_buttons = (
            host.radio_search_button,
            host.radio_check_button,
            host.radio_play_button,
            host.radio_favorite_button,
            host.radio_open_button,
            host.radio_stop_button,
        )
        for button in visible_buttons:
            assert button.isVisible()
            rect = QRect(button.mapTo(page, QPoint(0, 0)), button.size())
            assert page.rect().contains(rect), f"{button.objectName()} exceeds page bounds at {width}px"

        action_buttons = (
            host.radio_play_button,
            host.radio_favorite_button,
            host.radio_remove_favorite_button,
            host.radio_open_button,
            host.radio_stop_button,
        )
        visible_actions = [button for button in action_buttons if button.isVisible()]
        for index, first in enumerate(visible_actions):
            first_rect = QRect(first.mapTo(page, QPoint(0, 0)), first.size())
            for second in visible_actions[index + 1:]:
                second_rect = QRect(second.mapTo(page, QPoint(0, 0)), second.size())
                assert not first_rect.intersects(second_rect)

        host.radio_tabs.setCurrentIndex(2)
        qapp.processEvents()
        assert host.radio_clear_history_button.isVisible()
        assert not host.radio_clear_history_button.isEnabled()

        page.close()
        page.deleteLater()
        qapp.processEvents()


def test_requested_qt_dpi_factor_is_applied_when_configured(qapp):
    configured_scale = os.environ.get("QT_SCALE_FACTOR")
    if not configured_scale:
        return
    screen = qapp.primaryScreen()
    if screen is None:
        return
    assert abs(float(screen.devicePixelRatio()) - float(configured_scale)) < 0.05
