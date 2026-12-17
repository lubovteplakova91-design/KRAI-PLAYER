from types import SimpleNamespace

import pytest

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QListWidget, QListWidgetItem, QTabWidget, QWidget

from krai_player.ui.main_window import KraiMainWindow


def _tabs(count=12):
    widget = QTabWidget()
    for _ in range(count):
        widget.addTab(QWidget(), "Tab")
    return widget


def test_iptv_builder_declares_all_twelve_required_sections_in_order():
    import inspect

    source = inspect.getsource(KraiMainWindow._build_iptv_page)
    labels = [
        "Телевидение",
        "Все каналы",
        "Поиск",
        "Категории",
        "Избранное",
        "История просмотра",
        "EPG",
        "Страны",
        "IPTV-плейлисты",
        "Источники каналов",
        "Проверка доступности",
        "Настройки IPTV",
    ]
    positions = [source.index(f'"{label}"') for label in labels]
    assert positions == sorted(positions)
    assert source.count("self.iptv_tabs.addTab(") == 12


@pytest.mark.parametrize(
    ("tab_index", "attribute"),
    [
        (0, "iptv_channel_list"),
        (1, "iptv_all_channels_list"),
        (2, "iptv_search_results_list"),
        (4, "iptv_favorites_list"),
        (5, "iptv_history_list"),
        (10, "iptv_availability_list"),
    ],
)
def test_iptv_current_channel_list_resolves_each_channel_bearing_section(tab_index, attribute):
    lists = {
        "iptv_channel_list": object(),
        "iptv_all_channels_list": object(),
        "iptv_search_results_list": object(),
        "iptv_favorites_list": object(),
        "iptv_history_list": object(),
        "iptv_availability_list": object(),
    }
    owner = SimpleNamespace(
        iptv_tabs=SimpleNamespace(currentIndex=lambda: tab_index),
        **lists,
    )
    assert KraiMainWindow._iptv_current_list(owner) is getattr(owner, attribute)


def test_category_selection_sets_real_filter_and_opens_search_section(qtbot):
    owner = SimpleNamespace(
        iptv_group_combo=QComboBox(),
        iptv_tabs=_tabs(),
    )
    qtbot.addWidget(owner.iptv_group_combo)
    owner.iptv_group_combo.addItem("Все категории", "")
    owner.iptv_group_combo.addItem("Новости", "Новости")
    item = QListWidgetItem("Новости · 4")
    item.setData(Qt.UserRole, "Новости")

    KraiMainWindow._select_iptv_category_item(owner, item)

    assert owner.iptv_group_combo.currentData() == "Новости"
    assert owner.iptv_tabs.currentIndex() == 2


def test_country_selection_sets_real_filter_and_opens_search_section(qtbot):
    owner = SimpleNamespace(
        iptv_country_combo=QComboBox(),
        iptv_tabs=_tabs(),
    )
    qtbot.addWidget(owner.iptv_country_combo)
    owner.iptv_country_combo.addItem("Все страны", "")
    owner.iptv_country_combo.addItem("RU", "RU")
    item = QListWidgetItem("RU · 20")
    item.setData(Qt.UserRole, "RU")

    KraiMainWindow._select_iptv_country_item(owner, item)

    assert owner.iptv_country_combo.currentData() == "RU"
    assert owner.iptv_tabs.currentIndex() == 2


def test_populate_iptv_channel_view_preserves_channel_payload_and_selection(qtbot):
    target = QListWidget()
    qtbot.addWidget(target)
    channels = [
        {"name": "First", "url": "https://one.example/live", "country": "RU", "group": "Новости"},
        {"name": "Second", "url": "https://two.example/live", "country": "RU", "group": "Кино"},
    ]

    KraiMainWindow._populate_iptv_channel_view(
        SimpleNamespace(), target, channels, "https://two.example/live"
    )

    assert target.count() == 2
    assert target.item(target.currentRow()).data(Qt.UserRole)["name"] == "Second"
    assert target.item(0).data(Qt.UserRole)["url"] == "https://one.example/live"


def test_source_channel_overview_opens_selected_playlist_manager_entry(qtbot):
    sources = [{"id": "source-1", "name": "Authorized source"}]
    playlist_list = QListWidget()
    overview_list = QListWidget()
    tabs = _tabs()
    qtbot.addWidget(playlist_list)
    qtbot.addWidget(overview_list)
    for source in sources:
        item = QListWidgetItem(source["name"])
        item.setData(Qt.UserRole, source)
        playlist_list.addItem(item)
        overview_item = QListWidgetItem(source["name"])
        overview_item.setData(Qt.UserRole, source)
        overview_list.addItem(overview_item)

    owner = SimpleNamespace(
        iptv_sources_list=playlist_list,
        iptv_tabs=tabs,
    )
    KraiMainWindow._open_iptv_source_in_playlist_manager(owner, overview_list.item(0))

    assert playlist_list.currentItem().data(Qt.UserRole)["id"] == "source-1"
    assert tabs.currentIndex() == 8


def test_iptv_source_overview_reports_channel_counts_and_rights(qtbot):
    playlist_list = QListWidget()
    overview_list = QListWidget()
    summary = __import__("PySide6.QtWidgets", fromlist=["QLabel"]).QLabel()
    qtbot.addWidget(playlist_list)
    qtbot.addWidget(overview_list)
    qtbot.addWidget(summary)
    sources = [
        {"id": "s1", "name": "Local", "enabled": True, "rights_confirmed_by_user": True, "priority": 0, "kind": "local", "url": "/tmp/test.m3u"},
        {"id": "s2", "name": "Remote", "enabled": False, "rights_confirmed_by_user": False, "priority": 1, "kind": "m3u", "url": "https://example.test/list.m3u"},
    ]
    owner = SimpleNamespace(
        iptv_sources_list=playlist_list,
        iptv_source_channels_list=overview_list,
        iptv_sources_summary_lbl=summary,
        iptv_library=SimpleNamespace(sources=lambda: sources),
        iptv_channels=[
            {"source_id": "s1", "url": "https://a.example/live"},
            {"source_id": "s1", "url": "https://b.example/live"},
            {"source_id": "s2", "url": "https://c.example/live"},
        ],
    )

    KraiMainWindow._refresh_iptv_sources(owner)

    assert playlist_list.count() == 2
    assert overview_list.count() == 2
    assert "каналов: 2" in playlist_list.item(0).text()
    assert "права подтверждены пользователем" in overview_list.item(0).text()
    assert "Источников: 2" in summary.text()



def test_iptv_audio_and_subtitle_selectors_target_shared_libvlc_tracks(qtbot):
    audio_combo = QComboBox()
    subtitle_combo = QComboBox()
    qtbot.addWidget(audio_combo)
    qtbot.addWidget(subtitle_combo)
    selected = {"audio": [], "subtitle": []}
    engine = SimpleNamespace(
        get_current_audio_track=lambda: 2,
        get_current_subtitle_track=lambda: -1,
        set_audio_track=lambda value: selected["audio"].append(value),
        set_subtitle_track=lambda value: selected["subtitle"].append(value),
    )
    owner = SimpleNamespace(
        iptv_audio_track_combo=audio_combo,
        iptv_subtitle_track_combo=subtitle_combo,
        engine=engine,
    )

    KraiMainWindow._populate_iptv_track_choices(
        owner,
        [(1, "Русская AAC"), (2, "English AAC")],
        [(3, "Русские субтитры")],
    )

    assert audio_combo.currentData() == 2
    assert subtitle_combo.currentData() == -1
    audio_combo.setCurrentIndex(0)
    KraiMainWindow._on_iptv_audio_track_changed(owner, 0)
    subtitle_combo.setCurrentIndex(1)
    KraiMainWindow._on_iptv_subtitle_track_changed(owner, 1)
    assert selected == {"audio": [1], "subtitle": [3]}


def test_iptv_audio_selector_handles_no_audio_tracks_without_selecting_invalid_track(qtbot):
    audio_combo = QComboBox()
    subtitle_combo = QComboBox()
    qtbot.addWidget(audio_combo)
    qtbot.addWidget(subtitle_combo)
    selected = []
    owner = SimpleNamespace(
        iptv_audio_track_combo=audio_combo,
        iptv_subtitle_track_combo=subtitle_combo,
        engine=SimpleNamespace(
            get_current_audio_track=lambda: -1,
            get_current_subtitle_track=lambda: -1,
            set_audio_track=lambda value: selected.append(value),
            set_subtitle_track=lambda value: None,
        ),
    )
    KraiMainWindow._populate_iptv_track_choices(owner, [], [])

    assert audio_combo.currentData() is None
    KraiMainWindow._on_iptv_audio_track_changed(owner, 0)
    assert selected == []
    assert subtitle_combo.currentData() == -1
