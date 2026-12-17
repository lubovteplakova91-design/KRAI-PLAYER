from types import SimpleNamespace

import pytest

from krai_player.ui.main_window import (
    KraiMainWindow,
    _normalize_opacity_percent,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (100, 100),
        (99, 100),
        (98, 98),
        (97, 98),
        (96, 96),
        (95, 96),
        (94, 94),
        (12, 12),
        (11, 12),
        (10, 10),
        (9, 10),
        (0, 10),
        (101, 100),
        ("invalid", 100),
    ],
)
def test_opacity_is_clamped_and_snapped_to_two_percent_grid(raw, expected):
    assert _normalize_opacity_percent(raw) == expected


class FakeDatabase:
    def __init__(self):
        self.values = {}

    def set_setting(self, key, value):
        self.values[key] = str(value)


class FakeSlider:
    def __init__(self, value):
        self._value = value
        self.signals_blocked = False

    def value(self):
        return self._value

    def setValue(self, value):
        self._value = int(value)

    def blockSignals(self, blocked):
        previous = self.signals_blocked
        self.signals_blocked = bool(blocked)
        return previous


class FakeLabel:
    def __init__(self):
        self.text = ""

    def setText(self, value):
        self.text = value


def test_opacity_update_keeps_slider_label_saved_setting_and_window_in_sync():
    applied = []
    owner = SimpleNamespace(
        mini_opacity_slider=FakeSlider(97),
        mini_opacity_lbl=FakeLabel(),
        db=FakeDatabase(),
        _mini_mode=True,
        setWindowOpacity=applied.append,
    )

    KraiMainWindow.on_mini_opacity_changed(owner, 97)

    assert owner.mini_opacity_slider.value() == 98
    assert owner.mini_opacity_lbl.text == "98%"
    assert owner.db.values["mini_window_opacity"] == "98"
    assert applied == [0.98]
    assert owner.mini_opacity_slider.signals_blocked is False


def test_opacity_setting_is_saved_but_not_applied_to_normal_window():
    applied = []
    owner = SimpleNamespace(
        mini_opacity_slider=FakeSlider(84),
        mini_opacity_lbl=FakeLabel(),
        db=FakeDatabase(),
        _mini_mode=False,
        setWindowOpacity=applied.append,
    )

    KraiMainWindow.on_mini_opacity_changed(owner, 84)

    assert owner.mini_opacity_slider.value() == 84
    assert owner.mini_opacity_lbl.text == "84%"
    assert owner.db.values["mini_window_opacity"] == "84"
    assert applied == []
