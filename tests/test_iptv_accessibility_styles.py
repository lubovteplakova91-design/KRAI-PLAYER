from types import SimpleNamespace

from PySide6.QtCore import Qt

from krai_player.ui.main_window import KraiMainWindow


class FakeWidget:
    def __init__(self):
        self.style = ""
        self.uniform = False
        self.elide = None
        self.minimum = 0
        self.text = ""

    def setStyleSheet(self, value):
        self.style = value

    def setUniformItemSizes(self, value):
        self.uniform = bool(value)

    def setTextElideMode(self, value):
        self.elide = value

    def minimumHeight(self):
        return self.minimum

    def setMinimumHeight(self, value):
        self.minimum = value

    def setText(self, value):
        self.text = value


class FakePage:
    def __init__(self, button):
        self.button = button

    def findChildren(self, _widget_type):
        return [self.button]


def test_iptv_accessibility_styles_set_contrast_selection_and_elision():
    names = (
        "iptv_channel_list", "iptv_all_channels_list",
        "iptv_search_results_list", "iptv_categories_list",
        "iptv_favorites_list", "iptv_history_list",
        "iptv_epg_list", "iptv_countries_list",
        "iptv_sources_list", "iptv_source_channels_list",
        "iptv_availability_list",
    )
    lists = {name: FakeWidget() for name in names}
    button = FakeWidget()
    tabs = FakeWidget()
    inputs = {
        name: FakeWidget()
        for name in (
            "iptv_playlist_url", "iptv_epg_url",
            "iptv_search_input", "iptv_epg_search",
            "iptv_group_combo", "iptv_country_combo",
            "iptv_language_combo",
        )
    }
    owner = SimpleNamespace(
        **lists,
        **inputs,
        iptv_tabs=tabs,
        _iptv_page=FakePage(button),
    )

    KraiMainWindow._apply_iptv_accessibility_styles(owner)

    for widget in lists.values():
        assert "#E9F0F6" in widget.style
        assert "QListWidget::item:selected" in widget.style
        assert widget.uniform is True
        assert widget.elide == Qt.TextElideMode.ElideRight
    assert "QTabBar::tab:selected" in tabs.style
    assert "#FFFFFF" in tabs.style
    assert button.minimum >= 34
    assert "QPushButton:disabled" in button.style
    assert all("QLineEdit:focus" in widget.style for widget in inputs.values())
