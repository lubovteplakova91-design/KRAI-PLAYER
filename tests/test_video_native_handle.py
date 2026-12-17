from PySide6.QtCore import QEvent, QTimer
from PySide6.QtWidgets import QApplication

from krai_player.ui import main_window as window_module


class FakeWinApiFunction:
    def __init__(self, callback):
        self.callback = callback
        self.argtypes = None
        self.restype = None

    def __call__(self, *args):
        return self.callback(*args)


class FakeUser32:
    def __init__(self):
        self.style = 0
        self.IsWindow = FakeWinApiFunction(lambda _hwnd: 1)
        self.GetWindowLongPtrW = FakeWinApiFunction(
            lambda _hwnd, _index: self.style
        )
        self.SetWindowLongPtrW = FakeWinApiFunction(self._set_style)
        self.SetWindowPos = FakeWinApiFunction(lambda *_args: 1)

    def _set_style(self, _hwnd, _index, value):
        previous = self.style
        self.style = int(value)
        return previous


def test_video_surface_win_id_change_schedules_libvlc_rebind(monkeypatch):
    app = QApplication.instance() or QApplication([])
    scheduled = []
    calls = []
    monkeypatch.setattr(
        window_module.QTimer,
        "singleShot",
        lambda delay, callback: scheduled.append((delay, callback)),
    )
    surface = window_module.VideoSurface(
        lambda: None,
        native_handle_changed_callback=lambda: calls.append("rebind"),
    )

    surface.event(QEvent(QEvent.Type.WinIdChange))

    assert scheduled
    assert all(delay == 0 for delay, _callback in scheduled)
    # Native-window creation may emit WinIdChange more than once. Every event
    # must schedule a rebind; the production generation guard makes the latest
    # scheduled request authoritative.
    scheduled[-1][1]()
    assert calls == ["rebind"]
    surface.close()
    app.processEvents()


def test_windows_video_surface_enables_clip_children_on_valid_hwnd(monkeypatch):
    api = FakeUser32()
    monkeypatch.setattr(window_module.sys, "platform", "win32")
    monkeypatch.setattr(window_module.ctypes, "WinDLL", lambda *_args, **_kwargs: api, raising=False)

    assert window_module._ensure_video_surface_clip_children(321)
    assert api.style & 0x02000000


def test_windows_video_surface_does_not_change_invalid_hwnd(monkeypatch):
    api = FakeUser32()
    api.IsWindow = FakeWinApiFunction(lambda _hwnd: 0)
    monkeypatch.setattr(window_module.sys, "platform", "win32")
    monkeypatch.setattr(window_module.ctypes, "WinDLL", lambda *_args, **_kwargs: api, raising=False)

    assert not window_module._ensure_video_surface_clip_children(999)
    assert api.style == 0


def test_hiding_video_surface_cancels_pending_single_click_action():
    app = QApplication.instance() or QApplication([])
    surface = window_module.VideoSurface(lambda: None)
    surface.show()
    app.processEvents()
    surface._click_timer.start()
    assert surface._click_timer.isActive()

    surface.hide()
    app.processEvents()

    assert not surface._click_timer.isActive()
    surface.deleteLater()
    app.processEvents()
