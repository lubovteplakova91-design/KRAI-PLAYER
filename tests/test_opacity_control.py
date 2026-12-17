from types import SimpleNamespace

import pytest

from krai_player.ui.main_window import KraiMainWindow, _normalize_opacity_percent


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (100, 100),
        (98, 98),
        (96, 96),
        (10, 10),
        (9, 10),
        (0, 10),
        (101, 100),
        (97, 98),
        (99, 100),
        ("94", 94),
        ("not-a-number", 100),
    ],
)
def test_opacity_percent_is_clamped_and_normalized_to_two_percent_steps(raw, expected):
    assert _normalize_opacity_percent(raw) == expected


class FakeSlider:
    def __init__(self, value):
        self._value = value
        self.blocked = []

    def value(self):
        return self._value

    def setValue(self, value):
        self._value = int(value)

    def blockSignals(self, blocked):
        self.blocked.append(bool(blocked))


class FakeLabel:
    def __init__(self):
        self.text = ""

    def setText(self, text):
        self.text = str(text)


class FakeDatabase:
    def __init__(self):
        self.values = {}

    def set_setting(self, key, value):
        self.values[key] = str(value)


@pytest.mark.parametrize(
    ("requested", "expected"),
    [(98, 98), (97, 98), (99, 100), (10, 10), (7, 10), (150, 100)],
)
def test_opacity_handler_keeps_slider_label_database_and_window_in_sync(
    requested, expected
):
    opacity_values = []
    owner = SimpleNamespace(
        mini_opacity_slider=FakeSlider(100),
        mini_opacity_lbl=FakeLabel(),
        db=FakeDatabase(),
        _mini_mode=True,
        setWindowOpacity=opacity_values.append,
    )

    KraiMainWindow.on_mini_opacity_changed(owner, requested)

    assert owner.mini_opacity_slider.value() == expected
    assert owner.mini_opacity_lbl.text == f"{expected}%"
    assert owner.db.values["mini_window_opacity"] == str(expected)
    assert opacity_values == [expected / 100.0]
    expected_blocked = [True, False] if expected != 100 else []
    assert owner.mini_opacity_slider.blocked == expected_blocked


def test_opacity_preference_is_persisted_without_changing_normal_window_opacity():
    opacity_values = []
    owner = SimpleNamespace(
        mini_opacity_slider=FakeSlider(86),
        mini_opacity_lbl=FakeLabel(),
        db=FakeDatabase(),
        _mini_mode=False,
        setWindowOpacity=opacity_values.append,
    )

    KraiMainWindow.on_mini_opacity_changed(owner, 86)

    assert owner.mini_opacity_slider.value() == 86
    assert owner.mini_opacity_lbl.text == "86%"
    assert owner.db.values["mini_window_opacity"] == "86"
    assert opacity_values == []
