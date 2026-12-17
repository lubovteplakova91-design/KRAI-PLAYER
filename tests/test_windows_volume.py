from types import SimpleNamespace

import pytest

from krai_player.core.constants import DEFAULT_VOLUME
from krai_player.ui.main_window import KraiMainWindow, _normalize_volume_percent


class FakeSlider:
    def __init__(self, value=DEFAULT_VOLUME):
        self._value = int(value)
        self.blocked = []

    def value(self):
        return self._value

    def setValue(self, value):
        self._value = int(value)

    def blockSignals(self, value):
        self.blocked.append(bool(value))


class FakeLabel:
    def __init__(self):
        self.text = ""

    def setText(self, value):
        self.text = str(value)


class FakeEngine:
    def __init__(self, muted=False):
        self.volumes = []
        self.muted = bool(muted)
        self.mute_changes = []

    def set_volume(self, value):
        self.volumes.append(int(value))

    def is_muted(self):
        return self.muted

    def set_mute(self, value):
        self.muted = bool(value)
        self.mute_changes.append(self.muted)


class FakeDatabase:
    def __init__(self, value="50"):
        self.value = str(value)
        self.writes = []

    def get_setting(self, key, default=""):
        return self.value if key == "volume" else default

    def set_setting(self, key, value):
        self.writes.append((key, str(value)))
        if key == "volume":
            self.value = str(value)


def make_owner(value=80, *, muted=False):
    sliders = [FakeSlider(value) for _ in range(3)]
    labels = [FakeLabel() for _ in range(3)]
    owner = SimpleNamespace(
        vol_slider=sliders[0],
        fullscreen_vol_slider=sliders[1],
        visualizer_fullscreen_vol_slider=sliders[2],
        vol_lbl=labels[0],
        fullscreen_vol_lbl=labels[1],
        visualizer_fullscreen_vol_lbl=labels[2],
        _volume_percent=int(value),
        _windows_volume=None,
        engine=FakeEngine(muted=muted),
        db=FakeDatabase(str(value)),
        mute_states=[],
        osd_calls=[],
    )
    owner._set_volume_widgets = lambda requested: KraiMainWindow._set_volume_widgets(
        owner, requested
    )
    owner._apply_volume_percent = lambda requested, show_osd=False: (
        KraiMainWindow._apply_volume_percent(
            owner, requested, show_osd=show_osd
        )
    )
    owner._sync_mute_buttons = lambda muted_value: owner.mute_states.append(
        bool(muted_value)
    )
    owner._show_fullscreen_volume_osd = lambda: owner.osd_calls.append(
        (owner.vol_slider.value(), owner.engine.is_muted())
    )
    owner.toggle_mute = lambda: KraiMainWindow.toggle_mute(owner)
    return owner


def test_volume_grid_contains_every_even_level_from_100_down_to_zero():
    assert [_normalize_volume_percent(value) for value in range(100, -1, -2)] == list(
        range(100, -1, -2)
    )


@pytest.mark.parametrize(
    ("requested", "expected"),
    [
        (101, 100),
        (100, 100),
        (99, 100),
        (98, 98),
        (97, 98),
        (95, 96),
        (93, 94),
        (1, 2),
        (0, 0),
        (-1, 0),
        ("86", 86),
        ("bad", DEFAULT_VOLUME),
    ],
)
def test_volume_input_is_clamped_and_snapped_to_two_percent_grid(requested, expected):
    assert _normalize_volume_percent(requested) == expected


def test_dragging_slider_to_odd_value_updates_libvlc_all_controls_and_label():
    owner = make_owner(100)

    KraiMainWindow.on_volume_changed(owner, 97)

    assert owner.engine.volumes == [98]
    assert [owner.vol_slider.value(), owner.fullscreen_vol_slider.value(),
            owner.visualizer_fullscreen_vol_slider.value()] == [98, 98, 98]
    assert [owner.vol_lbl.text, owner.fullscreen_vol_lbl.text,
            owner.visualizer_fullscreen_vol_lbl.text] == ["98%", "98%", "98%"]
    assert owner.db.value == "98"


def test_repeated_even_slider_changes_keep_all_volume_surfaces_in_sync():
    owner = make_owner(100)

    for value in range(100, -1, -2):
        KraiMainWindow.on_volume_changed(owner, value)
        assert owner.engine.volumes[-1] == value
        assert owner.vol_slider.value() == value
        assert owner.fullscreen_vol_slider.value() == value
        assert owner.visualizer_fullscreen_vol_slider.value() == value
        assert owner.vol_lbl.text == f"{value}%"
        assert owner.fullscreen_vol_lbl.text == f"{value}%"
        assert owner.visualizer_fullscreen_vol_lbl.text == f"{value}%"
        assert owner.db.value == str(value)

    assert owner._windows_volume is None


def test_volume_up_and_down_hardware_commands_use_the_same_libvlc_path():
    owner = make_owner(80)

    assert KraiMainWindow.handle_media_key(owner, 2) == 82
    assert owner.engine.volumes == [82]
    assert owner.vol_slider.value() == 82
    assert owner.fullscreen_vol_slider.value() == 82
    assert owner.visualizer_fullscreen_vol_slider.value() == 82
    assert owner.vol_lbl.text == "82%"

    assert KraiMainWindow.handle_media_key(owner, -2) == 80
    assert owner.engine.volumes == [82, 80]
    assert owner.vol_slider.value() == 80
    assert owner.db.value == "80"
    assert owner._windows_volume is None


def test_volume_up_unmutes_but_mute_command_toggles_all_mute_state():
    owner = make_owner(80, muted=True)

    assert KraiMainWindow.handle_media_key(owner, 2) == 82
    assert owner.engine.muted is False
    assert owner.mute_states == [False]

    KraiMainWindow.handle_media_key(owner, "mute")
    assert owner.engine.muted is True
    assert owner.mute_states[-1] is True
    assert owner.osd_calls[-1] == (82, True)


def test_volume_zero_and_mute_remain_separate_states():
    owner = make_owner(2)

    KraiMainWindow.on_volume_changed(owner, 0)

    assert owner.engine.volumes == [0]
    assert owner.vol_slider.value() == 0
    assert owner.engine.muted is False


def test_saved_volume_fallback_restores_libvlc_and_all_visible_controls():
    owner = make_owner(80)
    owner._volume_sync_timer = SimpleNamespace(stop=lambda: None)
    owner.db.value = "37"

    value = KraiMainWindow._fallback_to_software_volume(owner)

    assert value == 38  # persisted integer is normalized to the nearest 2% step
    assert owner.engine.volumes == [38]
    assert owner.vol_slider.value() == 38
    assert owner.fullscreen_vol_slider.value() == 38
    assert owner.visualizer_fullscreen_vol_slider.value() == 38
    assert owner.vol_lbl.text == "38%"
    assert owner.db.value == "38"
