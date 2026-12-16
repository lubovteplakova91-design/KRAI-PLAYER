from types import SimpleNamespace

from krai_player.core.engine import KraiPlaybackEngine
from krai_player.ui.main_window import FullscreenWindow, KraiMainWindow


class FakeVideoPlayer:
    def __init__(self):
        self.calls = []
        self.bound = None
        self.fail_on = None

    def set_hwnd(self, handle):
        self.calls.append(handle)
        if handle == self.fail_on:
            raise RuntimeError("simulated SetVideoOutput failure")
        self.bound = handle

    def stop(self):
        pass

    def release(self):
        pass


def make_engine(monkeypatch, player):
    monkeypatch.setattr(KraiPlaybackEngine, "_init_vlc", lambda self: None)
    monkeypatch.setattr("krai_player.core.engine.sys.platform", "win32")
    engine = KraiPlaybackEngine()
    engine.poll_timer.stop()
    engine.player = player
    return engine


def test_engine_video_output_rebind_rolls_back_failed_hwnd(monkeypatch):
    player = FakeVideoPlayer()
    engine = make_engine(monkeypatch, player)
    assert engine.set_video_output(111)
    player.fail_on = 222

    assert not engine.set_video_output(222)
    assert player.calls == [111, 222, 111]
    assert player.bound == 111
    assert engine.video_widget_id == 111

    engine.release()


def test_engine_video_output_rejects_invalid_handle_and_missing_player(monkeypatch):
    player = FakeVideoPlayer()
    engine = make_engine(monkeypatch, player)
    assert not engine.set_video_output(0)
    assert player.calls == []

    engine.player = None
    assert not engine.set_video_output(333)
    assert engine.video_widget_id is None
    engine.release()


class FakeSurface:
    def __init__(self):
        self.bind_requests = 0

    def isVisible(self):
        return True

    def show(self):
        pass

    def setAttribute(self, *_args):
        pass

    def raise_(self):
        pass

    def winId(self):
        return 4242


def make_window_owner(path="first.mp4"):
    bound = []
    surface = FakeSurface()
    engine = SimpleNamespace(
        current_media_info={"media_type": "video"},
        current_path=path,
        set_video_output=lambda win_id: bound.append(win_id) or True,
    )
    owner = SimpleNamespace(
        _video_output_rebind_generation=0,
        _current_page_key="video",
        _visualizer_fullscreen=False,
        engine=engine,
        pages=SimpleNamespace(currentIndex=lambda: 0),
        video_surface=surface,
        _video_page_layout=SimpleNamespace(activate=lambda: None),
    )
    # Bind the production methods to the light-weight owner used by these
    # unbound-method tests, just as a KraiMainWindow instance would expose them.
    owner._invalidate_video_output_rebind = (
        lambda: KraiMainWindow._invalidate_video_output_rebind(owner)
    )
    owner._reattach_video_output = (
        lambda generation, expected_path:
            KraiMainWindow._reattach_video_output(owner, generation, expected_path)
    )
    return owner, bound


def test_old_video_rebind_callbacks_are_ignored_after_new_schedule(monkeypatch):
    scheduled = []
    monkeypatch.setattr(
        "krai_player.ui.main_window.QTimer.singleShot",
        lambda delay, callback: scheduled.append((delay, callback)),
    )
    owner, bound = make_window_owner("first.mp4")

    KraiMainWindow._schedule_video_output_rebind(owner)
    old_callbacks = list(scheduled)
    owner.engine.current_path = "second.mp4"
    scheduled.clear()
    KraiMainWindow._schedule_video_output_rebind(owner)
    new_callbacks = list(scheduled)

    for _delay, callback in old_callbacks:
        callback()
    assert bound == []

    for _delay, callback in new_callbacks:
        callback()
    assert bound == [4242] * 5


def test_video_rebind_callback_rejects_replaced_media_without_new_schedule(monkeypatch):
    scheduled = []
    monkeypatch.setattr(
        "krai_player.ui.main_window.QTimer.singleShot",
        lambda delay, callback: scheduled.append((delay, callback)),
    )
    owner, bound = make_window_owner("old.mp4")

    KraiMainWindow._schedule_video_output_rebind(owner)
    owner.engine.current_path = "new.mp4"
    scheduled[0][1]()

    assert bound == []


def test_video_rebind_is_suppressed_outside_video_page(monkeypatch):
    scheduled = []
    monkeypatch.setattr(
        "krai_player.ui.main_window.QTimer.singleShot",
        lambda delay, callback: scheduled.append((delay, callback)),
    )
    owner, bound = make_window_owner()
    owner._current_page_key = "music"

    KraiMainWindow._schedule_video_output_rebind(owner)
    assert scheduled == []
    assert bound == []



def test_fullscreen_video_surface_uses_full_parent_client_rect():
    class Rect:
        def __init__(self, x, y, width, height):
            self._rect = (x, y, width, height)

        def width(self):
            return self._rect[2]

        def height(self):
            return self._rect[3]

        def getRect(self):
            return self._rect

    class Page:
        def rect(self):
            return Rect(0, 0, 1920, 1080)

    class Surface:
        def __init__(self):
            self.current_geometry = Rect(0, 0, 900, 500)
            self.native = False
            self.raised = False

        def setGeometry(self, rect):
            self.current_geometry = rect

        def geometry(self):
            return self.current_geometry

        def setAttribute(self, attribute, enabled):
            self.native = bool(enabled)

        def winId(self):
            return 4242

        def raise_(self):
            self.raised = True

    bound = []
    surface = Surface()
    owner = SimpleNamespace(
        _is_fullscreen=True,
        video_surface=surface,
        _video_page=Page(),
        _video_page_layout=SimpleNamespace(activate=lambda: None),
        engine=SimpleNamespace(
            player=SimpleNamespace(has_vout=lambda: True),
            video_widget_id=4242,
            current_path="sample.mp4",
            set_video_output=lambda hwnd: bound.append(hwnd) or True,
        ),
        # Match the QWidget/QMainWindow interfaces used by production logging.
        geometry=lambda: Rect(0, 0, 1920, 1080),
        centralWidget=lambda: None,
        main_content=SimpleNamespace(geometry=lambda: Rect(0, 0, 1920, 1080)),
        pages=SimpleNamespace(geometry=lambda: Rect(0, 0, 1920, 1080)),
        screen=lambda: None,
        winId=lambda: 101,
    )

    KraiMainWindow._bind_fullscreen_video_output(owner)

    assert surface.current_geometry.getRect() == (0, 0, 1920, 1080)
    assert surface.native is True
    assert surface.raised is True
    assert bound == [4242]



def test_fullscreen_controls_are_positioned_at_bottom_of_monitor():
    from PySide6.QtCore import QPoint

    class Overlay:
        def __init__(self):
            self.geometry_args = None
            self.raised = False

        def setGeometry(self, *args):
            self.geometry_args = args

        def raise_(self):
            self.raised = True

    overlay = Overlay()
    window = SimpleNamespace(
        _controls_overlay=overlay,
        mapToGlobal=lambda point: QPoint(100 + point.x(), 200 + point.y()),
        width=lambda: 1920,
        height=lambda: 1080,
        CONTROLS_HEIGHT=154,
    )

    FullscreenWindow._position_controls_overlay(window)

    assert overlay.geometry_args == (100, 1126, 1920, 154)
    assert overlay.raised is True


def test_fullscreen_controls_do_not_hide_while_pointer_is_over_panel(monkeypatch):
    class Rect:
        def contains(self, point):
            return point == "inside-controls"

    class Overlay:
        def __init__(self):
            self.visible = True

        def geometry(self):
            return Rect()

        def isVisible(self):
            return self.visible

    class Timer:
        def __init__(self):
            self.started = []

        def start(self, delay):
            self.started.append(delay)

    overlay = Overlay()
    timer = Timer()
    owner = SimpleNamespace(
        _controls_overlay=overlay,
        _hide_controls_timer=timer,
        _fade_controls=lambda visible: (_ for _ in ()).throw(
            AssertionError("controls must stay visible while hovered")
        ),
    )
    monkeypatch.setattr(
        "krai_player.ui.main_window.QCursor.pos",
        staticmethod(lambda: "inside-controls"),
    )

    FullscreenWindow._hide_controls_if_idle(owner)

    assert timer.started == [900]
    assert overlay.visible is True


def test_fullscreen_controls_hide_when_pointer_is_outside_panel(monkeypatch):
    class Rect:
        def contains(self, point):
            return False

    class Overlay:
        def isVisible(self):
            return True

        def geometry(self):
            return Rect()

    faded = []
    owner = SimpleNamespace(
        _controls_overlay=Overlay(),
        _hide_controls_timer=SimpleNamespace(start=lambda _delay: None),
        _fade_controls=lambda visible: faded.append(visible),
    )
    monkeypatch.setattr(
        "krai_player.ui.main_window.QCursor.pos",
        staticmethod(lambda: "outside-controls"),
    )

    FullscreenWindow._hide_controls_if_idle(owner)

    assert faded == [False]
