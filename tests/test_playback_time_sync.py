from types import SimpleNamespace

from krai_player.ui.main_window import KraiMainWindow


class Label:
    def __init__(self):
        self.text = ""
        self.tooltip = ""

    def setText(self, value):
        self.text = value

    def setToolTip(self, value):
        self.tooltip = value


class Slider:
    def __init__(self):
        self.value = None
        self.enabled = None

    def setValue(self, value):
        self.value = value

    def setEnabled(self, enabled):
        self.enabled = bool(enabled)


class Database:
    def __init__(self):
        self.values = {}

    def get_setting(self, key, default=""):
        return self.values.get(key, default)

    def set_setting(self, key, value):
        self.values[key] = str(value)

    def update_playback_progress(self, *_args):
        pass


def _time_window(position, duration, *, remaining=False, media_type="video"):
    db = Database()
    db.values["time_display_mode"] = "remaining" if remaining else "elapsed"
    engine = SimpleNamespace(
        current_media_info={"media_type": media_type},
        current_path=None,
        crossfade_active=False,
        get_position_ms=lambda: position,
        get_duration_ms=lambda: duration,
    )
    fullscreen_total = Label()
    fullscreen_total.setText(
        f"{duration // 60000:02d}:{(duration // 1000) % 60:02d}"
        if duration > 0 else "—:—"
    )
    owner = SimpleNamespace(
        engine=engine,
        db=db,
        _is_seeking=False,
        _show_remaining_time=remaining,
        seek_slider=Slider(),
        fullscreen_seek_slider=Slider(),
        video_seek_slider=Slider(),
        cur_time_lbl=Label(),
        tot_time_lbl=Label(),
        video_cur_time_lbl=Label(),
        video_remaining_time_lbl=Label(),
        fullscreen_cur_time_lbl=Label(),
        fullscreen_tot_time_lbl=fullscreen_total,
        _ab_repeat_a_ms=None,
        _ab_repeat_b_ms=None,
        _ab_repeat_seek_in_progress=False,
        _crossfade_starting=False,
        _last_saved_pos=0,
        repeat_mode="off",
        shuffle_enabled=False,
        play_queue=[],
        queue_index=-1,
    )
    owner._update_video_seek_labels = lambda current, total: (
        KraiMainWindow._update_video_seek_labels(owner, current, total)
    )
    return owner


def test_engine_position_signal_updates_all_video_clocks_and_clamps_to_duration():
    window = _time_window(125_000, 90_000)

    KraiMainWindow.on_engine_position_changed(window, 125_000, 90_000)

    assert window.cur_time_lbl.text == "01:30"
    assert window.tot_time_lbl.text == "01:30"
    assert window.video_cur_time_lbl.text == "01:30"
    assert window.video_remaining_time_lbl.text == "−00:00"
    assert window.fullscreen_cur_time_lbl.text == "01:30"
    assert window.fullscreen_tot_time_lbl.text == "01:30"
    assert window.seek_slider.value == 1000
    assert window.fullscreen_seek_slider.value == 1000
    assert window.video_seek_slider.value == 1000
    assert window.video_seek_slider.enabled is True


def test_unknown_duration_still_updates_elapsed_video_time_and_disables_seek():
    window = _time_window(12_345, 0)

    KraiMainWindow.on_engine_position_changed(window, 12_345, 0)

    assert window.cur_time_lbl.text == "00:12"
    assert window.tot_time_lbl.text == "—:—"
    assert window.video_cur_time_lbl.text == "00:12"
    assert window.video_remaining_time_lbl.text == "—:—"
    assert window.fullscreen_cur_time_lbl.text == "00:12"
    assert window.fullscreen_tot_time_lbl.text == "—:—"
    assert window.video_seek_slider.enabled is False


def test_elapsed_remaining_toggle_is_shared_with_fullscreen_controls():
    window = _time_window(30_000, 90_000)

    KraiMainWindow.toggle_time_display_mode(window)

    assert window.db.values["time_display_mode"] == "remaining"
    assert window.cur_time_lbl.text == "−01:00"
    assert window.fullscreen_cur_time_lbl.text == "−01:00"
    assert window.fullscreen_tot_time_lbl.text == "01:30"


def test_remaining_mode_uses_real_duration_for_fullscreen_total_label():
    window = _time_window(30_000, 90_000, remaining=True)

    KraiMainWindow.on_engine_position_changed(window, 30_000, 90_000)

    assert window.cur_time_lbl.text == "−01:00"
    assert window.fullscreen_cur_time_lbl.text == "−01:00"
    assert window.fullscreen_tot_time_lbl.text == "01:30"
