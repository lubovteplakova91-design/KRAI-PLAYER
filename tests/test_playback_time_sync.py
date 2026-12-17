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
        visualizer_fullscreen_cur_time_lbl=Label(),
        visualizer_fullscreen_seek_slider=Slider(),
        visualizer_fullscreen_tot_time_lbl=Label(),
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



def test_position_signal_updates_fullscreen_visualizer_clock_and_seek():
    window = _time_window(45_000, 180_000, media_type="audio")

    KraiMainWindow.on_engine_position_changed(window, 45_000, 180_000)

    assert window.visualizer_fullscreen_cur_time_lbl.text == "00:45"
    assert window.visualizer_fullscreen_tot_time_lbl.text == "03:00"
    assert window.visualizer_fullscreen_seek_slider.value == 250


def test_time_format_toggle_updates_visualizer_fullscreen_clock():
    window = _time_window(30_000, 90_000, media_type="audio")

    KraiMainWindow.toggle_time_display_mode(window)

    assert window.cur_time_lbl.text == "−01:00"
    assert window.fullscreen_cur_time_lbl.text == "−01:00"
    assert window.visualizer_fullscreen_cur_time_lbl.text == "−01:00"


class CallableSlider:
    def __init__(self, value=0):
        self._value = int(value)

    def setValue(self, value):
        self._value = int(value)

    def value(self):
        return self._value


def test_fullscreen_visualizer_seek_release_uses_shared_libvlc_engine_position():
    slider = CallableSlider(625)
    selected = []
    owner = SimpleNamespace(
        engine=SimpleNamespace(
            get_duration_ms=lambda: 120_000,
            seek_ms=lambda value: selected.append(value),
        ),
        visualizer_fullscreen_seek_slider=slider,
        _is_seeking=True,
    )

    KraiMainWindow.on_visualizer_fullscreen_seek_released(owner)

    assert selected == [75_000]
    assert owner._is_seeking is False


def test_fullscreen_visualizer_seek_preview_uses_selected_position_and_display_mode():
    slider = Slider()
    slider.setValue(500)
    label = Label()
    owner = SimpleNamespace(
        engine=SimpleNamespace(get_duration_ms=lambda: 90_000),
        visualizer_fullscreen_cur_time_lbl=label,
        _show_remaining_time=True,
    )

    KraiMainWindow.on_visualizer_fullscreen_seek_moved(owner, 500)

    assert label.text == "−00:45"



class MiniWidget:
    def __init__(self):
        self.visible = True

    def hide(self):
        self.visible = False

    def show(self):
        self.visible = True


class MiniLayout:
    def __init__(self):
        self.margins = None

    def setContentsMargins(self, *values):
        self.margins = values


class MiniTransport(MiniWidget):
    def __init__(self):
        super().__init__()
        self._layout = MiniLayout()
        self.fixed_height = None
        self.minimum_height = None
        self.maximum_height = None

    def layout(self):
        return self._layout

    def setFixedHeight(self, value):
        self.fixed_height = value

    def setMinimumHeight(self, value):
        self.minimum_height = value

    def setMaximumHeight(self, value):
        self.maximum_height = value

    def setVisible(self, visible):
        self.visible = bool(visible)


class MiniButton(MiniWidget):
    def __init__(self):
        super().__init__()
        self.icon = None
        self.tooltip = ""

    def set_icon_name(self, value):
        self.icon = value

    def setToolTip(self, value):
        self.tooltip = value

    def setFocus(self, *_args):
        pass


class MiniDatabase:
    def get_setting(self, key, default=""):
        return "86" if key == "mini_window_opacity" else default


def _mini_window_owner():
    owner = SimpleNamespace(
        _mini_mode=False,
        _normal_window_size=None,
        _normal_minimum_size=None,
        _current_page_key="music",
        db=MiniDatabase(),
        main_content=MiniWidget(),
        transport_bar=MiniTransport(),
        now_title_lbl=MiniWidget(),
        now_sub_lbl=MiniWidget(),
        cur_time_lbl=MiniWidget(),
        seek_slider=MiniWidget(),
        tot_time_lbl=MiniWidget(),
        vol_slider=MiniWidget(),
        vol_lbl=MiniWidget(),
        shuffle_btn=MiniWidget(),
        repeat_btn=MiniWidget(),
        mini_mode_btn=MiniButton(),
        opacity_values=[],
        window_titles=[],
        resized=[],
        minimum_sizes=[],
        maximum_sizes=[],
    )
    from PySide6.QtCore import QSize

    owner.size = lambda: QSize(1280, 800)
    owner.minimumSize = lambda: QSize(680, 420)
    owner.setWindowOpacity = owner.opacity_values.append
    owner.setWindowTitle = owner.window_titles.append
    owner.resize = lambda *args: owner.resized.append(args)
    owner.setMinimumSize = lambda *args: owner.minimum_sizes.append(args)
    owner.setMaximumSize = lambda *args: owner.maximum_sizes.append(args)
    owner.raise_ = lambda: None
    owner.activateWindow = lambda: None
    return owner


def test_mini_player_keeps_title_clock_seek_and_volume_visible():
    owner = _mini_window_owner()

    KraiMainWindow.toggle_mini_mode(owner)

    assert owner._mini_mode is True
    assert owner.now_title_lbl.visible is True
    assert owner.cur_time_lbl.visible is True
    assert owner.seek_slider.visible is True
    assert owner.tot_time_lbl.visible is True
    assert owner.vol_slider.visible is True
    assert owner.vol_lbl.visible is True
    assert owner.now_sub_lbl.visible is False
    assert owner.shuffle_btn.visible is False
    assert owner.repeat_btn.visible is False
    assert owner.window_titles == ["KRAI PLAYER — Mini"]
    assert owner.opacity_values == [0.86]


def test_restoring_from_mini_player_restores_secondary_controls_and_window():
    owner = _mini_window_owner()

    KraiMainWindow.toggle_mini_mode(owner)
    KraiMainWindow.toggle_mini_mode(owner)

    assert owner._mini_mode is False
    assert owner.main_content.visible is True
    assert owner.now_title_lbl.visible is True
    assert owner.now_sub_lbl.visible is True
    assert owner.cur_time_lbl.visible is True
    assert owner.seek_slider.visible is True
    assert owner.tot_time_lbl.visible is True
    assert owner.vol_slider.visible is True
    assert owner.vol_lbl.visible is True
    assert owner.shuffle_btn.visible is True
    assert owner.repeat_btn.visible is True
    assert owner.opacity_values == [0.86, 1.0]



def test_windowed_video_clock_updates_from_libvlc_position_on_video_page():
    window = _time_window(0, 90_000, media_type="audio")
    # Simulate the Video page being visible while metadata is temporarily
    # stale across a Music↔Video transition. The incoming position signal
    # remains the sole source of truth for the visible windowed video clock.
    window._current_page_key = "video"
    window.engine.current_media_info = {}

    KraiMainWindow.on_engine_position_changed(window, 15_000, 90_000)
    assert window.video_cur_time_lbl.text == "00:15"
    assert window.video_remaining_time_lbl.text == "−01:15"

    KraiMainWindow.on_engine_position_changed(window, 32_000, 90_000)
    assert window.video_cur_time_lbl.text == "00:32"
    assert window.video_remaining_time_lbl.text == "−00:58"

    KraiMainWindow.on_engine_position_changed(window, 44_000, 90_000)
    assert window.video_cur_time_lbl.text == "00:44"
    assert window.video_remaining_time_lbl.text == "−00:46"
    # LibVLC metadata has not yet identified a video, so seeking remains disabled
    # even though the Video page clock keeps following position signals.
    assert window.video_seek_slider.enabled is False


def test_windowed_video_clock_keeps_libvlc_duration_and_pause_position():
    window = _time_window(0, 120_000, media_type="video")
    window._current_page_key = "video"

    KraiMainWindow.on_engine_position_changed(window, 61_000, 120_000)
    assert window.video_cur_time_lbl.text == "01:01"
    assert window.video_remaining_time_lbl.text == "−00:59"

    # No independent elapsed-time timer is involved. A paused playback emits
    # no newer LibVLC position signal; the displayed position remains stable.
    assert window.video_cur_time_lbl.text == "01:01"
    KraiMainWindow.on_engine_position_changed(window, 76_500, 120_000)
    assert window.video_cur_time_lbl.text == "01:16"
    assert window.video_remaining_time_lbl.text == "−00:43"
