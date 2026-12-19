from types import SimpleNamespace

from krai_player.core import engine as engine_module
from krai_player.core.engine import KraiPlaybackEngine
from krai_player.ui.main_window import FullscreenWindow, KraiMainWindow


class FakeVideoPlayer:
    def __init__(self):
        self.calls = []
        self.bound = None
        self.fail_on = None

    def set_hwnd(self, handle):
        self.calls.append(("hwnd", handle))
        if handle == self.fail_on:
            raise RuntimeError("simulated SetVideoOutput failure")
        self.bound = handle

    def set_media(self, media):
        self.calls.append(("media", media))

    def play(self):
        self.calls.append(("play",))
        return 0

    def has_vout(self):
        return True

    def stop(self):
        pass

    def release(self):
        pass


def make_engine(monkeypatch, player):
    monkeypatch.setattr(KraiPlaybackEngine, "_init_vlc", lambda self: None)
    monkeypatch.setattr("krai_player.core.engine.sys.platform", "win32")
    monkeypatch.setattr(engine_module, "_is_valid_window_handle", lambda _handle: True)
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
    assert player.calls == [("hwnd", 111), ("hwnd", 222), ("hwnd", 111)]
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
        set_video_output=lambda win_id, force=False: bound.append(win_id) or True,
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
        lambda generation, expected_path, force=False:
            KraiMainWindow._reattach_video_output(
                owner, generation, expected_path, force=force
            )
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
    assert bound == [4242]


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



def _ensure_qt_application():
    """Create/reuse a real Qt application for QWidget integration tests."""
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_fullscreen_hides_the_entire_video_library_container_and_restores_stretch():
    from PySide6.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout, QWidget
    from krai_player.ui.main_window import _set_fullscreen_video_layout_stretch

    app = _ensure_qt_application()
    page = QWidget()
    layout = QVBoxLayout(page)
    layout.setContentsMargins(0, 0, 0, 0)
    surface = QWidget(page)
    surface.setMinimumSize(0, 0)
    container = QFrame(page)
    container.setObjectName("VideoListsContainer")
    row = QHBoxLayout(container)
    library = QWidget()
    queue = QWidget()
    library.setMinimumHeight(240)
    queue.setMinimumHeight(240)
    row.addWidget(library)
    row.addWidget(queue)
    layout.addWidget(surface, 3)
    layout.addWidget(container, 2)
    page.resize(1280, 720)
    page.show()
    app.processEvents()
    layout.activate()

    assert layout.indexOf(container) >= 0
    assert container.isVisible()
    saved = _set_fullscreen_video_layout_stretch(
        layout, surface, container, True
    )
    assert saved == (3, 2)
    container.hide()
    layout.activate()
    app.processEvents()
    assert container.isHidden()
    assert layout.stretch(layout.indexOf(container)) == 0
    assert layout.stretch(layout.indexOf(surface)) == 1
    assert surface.geometry() == page.rect()

    _set_fullscreen_video_layout_stretch(
        layout, surface, container, False, saved=saved
    )
    container.show()
    layout.activate()
    app.processEvents()
    assert not container.isHidden()
    assert layout.stretch(layout.indexOf(container)) == 2
    assert layout.stretch(layout.indexOf(surface)) == 3

    page.deleteLater()
    app.processEvents()


def test_fullscreen_visibility_snapshot_ignores_hidden_ancestor_but_respects_explicit_hide():
    from PySide6.QtWidgets import QWidget
    from krai_player.ui.main_window import _fullscreen_widget_visible

    app = _ensure_qt_application()
    parent = QWidget()
    child = QWidget(parent)
    parent.show()
    child.show()
    app.processEvents()
    assert _fullscreen_widget_visible(child) is True

    parent.hide()
    app.processEvents()
    assert child.isVisible() is False
    assert child.isHidden() is False
    assert _fullscreen_widget_visible(child) is True

    parent.show()
    child.hide()
    app.processEvents()
    assert _fullscreen_widget_visible(child) is False

    parent.deleteLater()
    app.processEvents()


def test_fullscreen_video_surface_uses_full_parent_client_rect():
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QMainWindow, QVBoxLayout, QWidget

    app = _ensure_qt_application()
    main_window = QMainWindow()
    main_window.setGeometry(0, 0, 1920, 1080)

    central = QWidget(main_window)
    main_window.setCentralWidget(central)
    main_content = QWidget(central)
    main_content.setGeometry(0, 0, 1920, 1080)
    pages = QWidget(main_content)
    pages.setGeometry(0, 0, 1920, 1080)
    page = QWidget(pages)
    page.setGeometry(0, 0, 1920, 1080)
    page_layout = QVBoxLayout(page)
    page_layout.setContentsMargins(0, 0, 0, 0)
    surface = QWidget(page)
    page_layout.addWidget(surface)

    bound = []
    main_window._is_fullscreen = True
    main_window.video_surface = surface
    main_window._video_page = page
    main_window._video_page_layout = page_layout
    main_window.main_content = main_content
    main_window.pages = pages
    main_window.engine = SimpleNamespace(
        player=SimpleNamespace(has_vout=lambda: True),
        video_widget_id=0,
        current_path="sample.mp4",
        set_video_output=lambda hwnd: bound.append(hwnd) or True,
    )

    main_window.show()
    app.processEvents()
    page.setGeometry(0, 0, 1920, 1080)
    main_window._video_page_layout.activate()
    original_parent = surface.parentWidget()
    original_hwnd = int(surface.winId())

    KraiMainWindow._bind_fullscreen_video_output(main_window)

    assert surface.parentWidget() is original_parent
    assert int(surface.winId()) == original_hwnd
    assert surface.geometry() == page.rect()
    assert surface.geometry().getRect() == (0, 0, 1920, 1080)
    assert surface.testAttribute(Qt.WA_NativeWindow) is True
    assert bound == [int(surface.winId())]

    main_window.hide()
    main_window.deleteLater()
    app.processEvents()


def test_fullscreen_controls_are_positioned_at_bottom_of_monitor():
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtWidgets import QWidget

    app = _ensure_qt_application()
    window = FullscreenWindow(lambda: None, transparent_overlay=True)
    window.setGeometry(100, 200, 1920, 1080)
    overlay = QWidget()
    window.set_controls_overlay(overlay)
    window.show()
    app.processEvents()
    window.setGeometry(100, 200, 1920, 1080)
    app.processEvents()

    origin = window.mapToGlobal(QPoint(0, 0))
    window._position_controls_overlay()

    assert origin == QPoint(100, 200)
    assert overlay.isWindow() is True
    assert bool(overlay.windowFlags() & Qt.WindowStaysOnTopHint)
    assert overlay.geometry().getRect() == (100, 1126, 1920, 154)

    window._hide_controls_timer.stop()
    window._cursor_poll_timer.stop()
    overlay.hide()
    window.hide()
    overlay.deleteLater()
    window.deleteLater()
    app.processEvents()


def test_fullscreen_controls_do_not_hide_while_pointer_is_over_panel(monkeypatch):
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QWidget

    app = _ensure_qt_application()
    window = FullscreenWindow(lambda: None, transparent_overlay=True)
    window.setGeometry(0, 0, 1920, 1080)
    overlay = QWidget()
    window.set_controls_overlay(overlay)
    window.show()
    app.processEvents()
    window._position_controls_overlay()
    window._show_controls()

    from PySide6.QtTest import QTest
    QTest.qWait(280)
    assert overlay.isVisible()

    monkeypatch.setattr(
        "krai_player.ui.main_window.QCursor.pos",
        staticmethod(lambda: overlay.geometry().center()),
    )
    window._hide_controls_if_idle()

    assert window._hide_controls_timer.isActive()
    assert overlay.isVisible()

    window._hide_controls_timer.stop()
    window._cursor_poll_timer.stop()
    window._controls_animation.stop()
    overlay.hide()
    window.hide()
    overlay.deleteLater()
    window.deleteLater()
    app.processEvents()


def test_fullscreen_controls_auto_hide_and_reappear_at_bottom(monkeypatch):
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QWidget
    from PySide6.QtTest import QTest

    app = _ensure_qt_application()
    window = FullscreenWindow(lambda: None, transparent_overlay=True)
    window.setGeometry(0, 0, 1920, 1080)
    overlay = QWidget()
    window.set_controls_overlay(overlay)
    window.show()
    app.processEvents()
    window._position_controls_overlay()

    # Start visible, then place the real global cursor outside the tool window.
    window._show_controls()
    QTest.qWait(280)
    assert overlay.isVisible()
    monkeypatch.setattr(
        "krai_player.ui.main_window.QCursor.pos",
        staticmethod(lambda: QPoint(300, 300)),
    )
    window._hide_controls_if_idle()
    QTest.qWait(320)
    assert not overlay.isVisible()

    # Moving into the fullscreen bottom hot-zone reveals the same panel again.
    window._last_cursor_position = QPoint(-10, -10)
    monkeypatch.setattr(
        "krai_player.ui.main_window.QCursor.pos",
        staticmethod(lambda: QPoint(500, 1000)),
    )
    window._poll_cursor_position()
    QTest.qWait(280)
    assert overlay.isVisible()

    window._hide_controls_timer.stop()
    window._cursor_poll_timer.stop()
    window._controls_animation.stop()
    overlay.hide()
    window.hide()
    overlay.deleteLater()
    window.deleteLater()
    app.processEvents()


def test_fullscreen_control_overlay_tracks_owner_and_restores_after_hide():
    from PySide6.QtWidgets import QWidget
    from PySide6.QtTest import QTest

    app = _ensure_qt_application()
    owner = QWidget()
    window = FullscreenWindow(
        lambda: None, parent=owner, transparent_overlay=True
    )
    overlay = QWidget()
    window.set_controls_overlay(overlay)

    # The controller and clickable tool panel are sibling windows owned by the
    # application, not unrelated top-level windows with independent Z-order.
    assert window.parentWidget() is owner
    assert overlay.parentWidget() is owner
    assert overlay.isWindow() is True

    owner.show()
    window.show()
    app.processEvents()
    window.start_mouse_tracking()
    QTest.qWait(280)
    assert overlay.isVisible()
    assert window._cursor_poll_timer.isActive()

    # Minimize/restore is represented by the controller's hide/show lifecycle.
    window.hide()
    app.processEvents()
    assert not overlay.isVisible()
    assert not window._cursor_poll_timer.isActive()
    assert not window._hide_controls_timer.isActive()

    window.show()
    app.processEvents()
    QTest.qWait(280)
    assert overlay.isVisible()
    assert window._cursor_poll_timer.isActive()
    assert window._hide_controls_timer.isActive()

    window.stop_mouse_tracking()
    owner.hide()
    overlay.deleteLater()
    window.deleteLater()
    owner.deleteLater()
    app.processEvents()


def test_non_window_control_child_uses_parent_local_coordinates():
    from PySide6.QtWidgets import QWidget

    app = _ensure_qt_application()
    window = FullscreenWindow(lambda: None)
    window.setGeometry(100, 200, 1920, 1080)
    child_overlay = QWidget(window)
    window._controls_overlay = child_overlay

    window._position_controls_overlay()

    assert child_overlay.isWindow() is False
    assert child_overlay.geometry().getRect() == (0, 926, 1920, 154)

    window.hide()
    window.deleteLater()
    app.processEvents()



def test_engine_video_output_rejects_stale_windows_hwnd(monkeypatch):
    player = FakeVideoPlayer()
    engine = make_engine(monkeypatch, player)
    monkeypatch.setattr(engine_module, "_is_valid_window_handle", lambda _handle: False)

    assert not engine.set_video_output(9876)
    assert player.calls == []
    assert engine.video_widget_id is None

    engine.release()


def test_fullscreen_geometry_sync_is_coalesced_by_resize_events(monkeypatch):
    scheduled = []
    monkeypatch.setattr(
        "krai_player.ui.main_window.QTimer.singleShot",
        lambda delay, callback: scheduled.append((delay, callback)),
    )
    owner = SimpleNamespace(
        _is_fullscreen=True,
        _video_geometry_sync_pending=False,
    )
    owner._sync_fullscreen_video_geometry = lambda: None

    KraiMainWindow._queue_fullscreen_video_geometry_sync(owner)
    KraiMainWindow._queue_fullscreen_video_geometry_sync(owner)

    assert len(scheduled) == 1
    assert scheduled[0][0] == 0
    assert owner._video_geometry_sync_pending is True


def test_fullscreen_sync_does_not_rebind_an_already_current_hwnd(monkeypatch):
    from PySide6.QtWidgets import QMainWindow, QVBoxLayout, QWidget

    app = _ensure_qt_application()
    main_window = QMainWindow()
    central = QWidget(main_window)
    main_window.setCentralWidget(central)
    main_content = QWidget(central)
    pages = QWidget(main_content)
    page = QWidget(pages)
    page_layout = QVBoxLayout(page)
    page_layout.setContentsMargins(0, 0, 0, 0)
    surface = QWidget(page)
    page_layout.addWidget(surface)

    main_window._is_fullscreen = True
    main_window.video_surface = surface
    main_window._video_page = page
    main_window._video_page_layout = page_layout
    main_window.main_content = main_content
    main_window.pages = pages
    hwnd = int(surface.winId())
    bind_calls = []
    main_window.engine = SimpleNamespace(
        player=SimpleNamespace(has_vout=lambda: True),
        video_widget_id=hwnd,
        set_video_output=lambda value: bind_calls.append(value) or True,
    )

    main_window.show()
    app.processEvents()
    page.resize(1280, 720)
    page_layout.activate()
    expected_geometry = surface.geometry()

    assert KraiMainWindow._bind_fullscreen_video_output(main_window) is True
    assert surface.geometry() == expected_geometry
    assert bind_calls == []

    main_window.hide()
    main_window.deleteLater()
    app.processEvents()


def test_qt_native_video_surface_and_library_container_survive_20_fullscreen_cycles_offscreen():
    from PySide6.QtWidgets import QFrame, QHBoxLayout, QMainWindow, QVBoxLayout, QWidget
    from krai_player.ui.main_window import VideoSurface, _set_fullscreen_video_layout_stretch

    app = _ensure_qt_application()
    host = QMainWindow()
    host.resize(1280, 720)
    page = QWidget()
    layout = QVBoxLayout(page)
    layout.setContentsMargins(0, 0, 0, 0)
    surface = VideoSurface(lambda: None, parent=page)
    surface.setMinimumSize(0, 0)
    container = QFrame(page)
    container.setObjectName("VideoListsContainer")
    row = QHBoxLayout(container)
    library = QWidget()
    queue = QWidget()
    library.setMinimumHeight(220)
    queue.setMinimumHeight(220)
    row.addWidget(library)
    row.addWidget(queue)
    layout.addWidget(surface, 3)
    layout.addWidget(container, 2)
    host.setCentralWidget(page)
    host.show()
    app.processEvents()
    original_hwnd = int(surface.winId())
    original_parent = surface.parentWidget()
    for cycle in range(20):
        windowed_lower_row_height = page.height() - surface.height()
        assert windowed_lower_row_height > 0, f"library row must be visible before cycle {cycle + 1}"
        saved = _set_fullscreen_video_layout_stretch(
            layout, surface, container, True
        )
        container.hide()
        host.showFullScreen()
        app.processEvents()
        layout.activate()
        app.processEvents()
        assert container.isHidden(), f"library row remained visible in fullscreen cycle {cycle + 1}"
        assert surface.geometry() == page.rect(), f"fullscreen cycle {cycle + 1}"
        assert int(surface.winId()) == original_hwnd, f"HWND changed in fullscreen cycle {cycle + 1}"
        assert surface.parentWidget() is original_parent

        host.showNormal()
        host.resize(1280 + (cycle % 3) * 80, 720 + (cycle % 2) * 60)
        container.show()
        _set_fullscreen_video_layout_stretch(
            layout, surface, container, False, saved=saved
        )
        app.processEvents()
        layout.activate()
        app.processEvents()
        assert not container.isHidden(), f"library row was not restored after cycle {cycle + 1}"
        # In windowed mode the lower library/queue row must retain its
        # original height; only fullscreen collapses that row and gives the
        # entire page client rect to VideoSurface.
        assert surface.x() == 0 and surface.y() == 0, f"windowed origin cycle {cycle + 1}"
        assert surface.width() == page.width(), f"windowed width cycle {cycle + 1}"
        assert page.height() - surface.height() == windowed_lower_row_height, (
            f"windowed library-row height drifted in cycle {cycle + 1}: "
            f"{page.height() - surface.height()} != {windowed_lower_row_height}"
        )
        assert int(surface.winId()) == original_hwnd, f"HWND changed after exit {cycle + 1}"
        assert surface.parentWidget() is original_parent

    host.hide()
    host.deleteLater()
    app.processEvents()


def test_video_music_tab_round_trips_keep_libvlc_on_current_surface_hwnd(monkeypatch):
    from PySide6.QtWidgets import QStackedWidget, QVBoxLayout, QWidget
    from krai_player.ui.main_window import VideoSurface

    app = _ensure_qt_application()
    host = QWidget()
    host.resize(1280, 720)
    stack = QStackedWidget(host)
    video_page = QWidget()
    video_layout = QVBoxLayout(video_page)
    video_layout.setContentsMargins(0, 0, 0, 0)
    music_page = QWidget()
    surface = VideoSurface(lambda: None)
    video_layout.addWidget(surface)
    stack.addWidget(video_page)
    stack.addWidget(music_page)
    host_layout = QVBoxLayout(host)
    host_layout.setContentsMargins(0, 0, 0, 0)
    host_layout.addWidget(stack)

    bound_handles = []
    force_rebinds = []
    def bind_video_output(hwnd, force=False):
        bound_handles.append(int(hwnd))
        force_rebinds.append(bool(force))
        return True

    engine = SimpleNamespace(
        current_media_info={"media_type": "video"},
        current_path="round-trip.mp4",
        video_widget_id=0,
        set_video_output=bind_video_output,
    )
    owner = SimpleNamespace(
        _video_output_rebind_generation=0,
        _current_page_key="video",
        _visualizer_fullscreen=False,
        _shutdown_requested=False,
        _is_fullscreen=False,
        engine=engine,
        pages=stack,
        video_surface=surface,
        _video_page_layout=video_layout,
    )
    owner._invalidate_video_output_rebind = (
        lambda: KraiMainWindow._invalidate_video_output_rebind(owner)
    )
    owner._reattach_video_output = (
        lambda generation, expected_path, force=False:
            KraiMainWindow._reattach_video_output(
                owner, generation, expected_path, force=force
            )
    )
    owner._schedule_video_output_rebind = (
        lambda force=False:
            KraiMainWindow._schedule_video_output_rebind(owner, force=force)
    )
    owner._on_video_surface_native_handle_changed = (
        lambda: KraiMainWindow._on_video_surface_native_handle_changed(owner)
    )
    surface._native_handle_changed_callback = owner._on_video_surface_native_handle_changed

    host.show()
    app.processEvents()
    original_parent = surface.parentWidget()
    original_hwnd = int(surface.winId())
    assert original_hwnd > 0

    scenarios = [
        ["video", "music", "video"],
        ["video", "music", "video", "music", "video"],
        ["video", "music", "video", "music", "video", "music", "video"],
        ["video", "music", "video"],
        ["video", "music", "video"],
        ["video", "music", "video", "music", "video"],
    ]
    for scenario_index, scenario in enumerate(scenarios):
        for cycle in range(20):
            for page_key in scenario:
                owner._current_page_key = page_key
                stack.setCurrentIndex(0 if page_key == "video" else 1)
                app.processEvents()
                if page_key == "video":
                    assert surface.isVisible(), (
                        f"scenario {scenario_index + 1}, cycle {cycle + 1}: "
                        "VideoSurface did not become visible"
                    )
                    assert surface.parentWidget() is original_parent
                    current_hwnd = int(surface.winId())
                    assert current_hwnd > 0
                    assert bound_handles, (
                        f"scenario {scenario_index + 1}, cycle {cycle + 1}: "
                        "no LibVLC bind was requested"
                    )
                    assert bound_handles[-1] == current_hwnd, (
                        f"scenario {scenario_index + 1}, cycle {cycle + 1}: "
                        f"LibVLC={bound_handles[-1]:#x}, surface={current_hwnd:#x}"
                    )
                    assert force_rebinds[-1] is True, (
                        f"scenario {scenario_index + 1}, cycle {cycle + 1}: "
                        "returning VideoSurface did not force a same-HWND LibVLC bind"
                    )
                else:
                    assert not surface.isVisible()

            # Exercise fullscreen only after the Video -> Music -> Video
            # round-trip, which is the user's reported failure sequence.
            host.showFullScreen()
            app.processEvents()
            video_layout.activate()
            app.processEvents()
            assert surface.isVisible()
            assert surface.geometry() == video_page.rect(), (
                f"scenario {scenario_index + 1}, cycle {cycle + 1}: "
                f"fullscreen surface={surface.geometry().getRect()}, "
                f"page={video_page.rect().getRect()}"
            )
            assert int(surface.winId()) == bound_handles[-1]
            host.showNormal()
            app.processEvents()
            video_layout.activate()
            assert surface.geometry() == video_page.rect()

    assert len(bound_handles) >= 120
    host.hide()
    host.deleteLater()
    app.processEvents()


def test_engine_force_reapplies_same_hwnd_to_libvlc(monkeypatch):
    player = FakeVideoPlayer()
    engine = make_engine(monkeypatch, player)
    engine.video_widget_id = 4242

    assert engine.set_video_output(4242, force=True)
    assert player.calls == [("hwnd", 4242)]
    assert engine.video_widget_id == 4242

    engine.release()


def test_load_and_play_reapplies_current_hwnd_after_video_media_replacement(
    monkeypatch, tmp_path
):
    from types import SimpleNamespace

    player = FakeVideoPlayer()
    engine = make_engine(monkeypatch, player)
    engine.video_widget_id = 4242
    media_object = object()
    engine.instance = SimpleNamespace(media_new=lambda _path: media_object, release=lambda: None)
    engine._apply_equalizer = lambda: None
    engine._autodetect_external_subtitle = lambda _path: None
    monkeypatch.setattr(
        "krai_player.core.engine.QTimer.singleShot",
        lambda *_args: None,
    )
    video_file = tmp_path / "episode-02.mp4"
    video_file.write_bytes(b"test media placeholder")

    engine.load_and_play(
        str(video_file),
        {"media_type": "video", "title": "Episode 2"},
    )

    assert player.calls == [
        ("media", media_object),
        ("hwnd", 4242),
        ("play",),
    ]
    assert engine.video_widget_id == 4242

    engine.release()


def test_twenty_video_episode_replacements_reapply_same_hwnd_in_media_order(
    monkeypatch, tmp_path
):
    from types import SimpleNamespace

    player = FakeVideoPlayer()
    engine = make_engine(monkeypatch, player)
    engine.video_widget_id = 4242
    engine.instance = SimpleNamespace(media_new=lambda path: path, release=lambda: None)
    engine._apply_equalizer = lambda: None
    engine._autodetect_external_subtitle = lambda _path: None
    monkeypatch.setattr(
        "krai_player.core.engine.QTimer.singleShot",
        lambda *_args: None,
    )

    episode_paths = []
    for index in range(1, 6):
        path = tmp_path / f"S01E{index:02d}.mp4"
        path.write_bytes(b"test media placeholder")
        episode_paths.append(str(path))

    # Mix forward, backward, and automatic-style repeated handoffs. Each
    # replacement must bind the persistent VideoSurface HWND after set_media
    # and before play, even though its numeric value never changes.
    sequence = (
        episode_paths
        + list(reversed(episode_paths[:-1]))
        + episode_paths[1:]
        + [episode_paths[0]]
    ) * 2
    for path in sequence:
        player.calls.clear()
        engine.load_and_play(path, {"media_type": "video", "title": path})
        assert player.calls == [
            ("media", path),
            ("hwnd", 4242),
            ("play",),
        ], f"video output not rebound for {path}"
        assert engine.video_widget_id == 4242

    assert len(sequence) >= 20
    engine.release()


def test_manual_next_and_previous_episode_commands_use_the_existing_queue():
    queue = [
        {"file_path": "S01E01.mp4", "media_type": "video"},
        {"file_path": "S01E02.mp4", "media_type": "video"},
        {"file_path": "S01E03.mp4", "media_type": "video"},
    ]
    loaded = []
    owner = SimpleNamespace(
        play_queue=queue,
        queue_index=0,
        shuffle_enabled=False,
        engine=SimpleNamespace(
            current_media_info={"media_type": "video"},
            current_path="S01E01.mp4",
        ),
        _find_queue_index_for_current_media=lambda: 0,
        play_media_item=lambda item, **kwargs: loaded.append((item, kwargs)),
    )

    KraiMainWindow.play_next(owner)
    assert loaded[-1][0] == queue[1]
    assert loaded[-1][1] == {
        "queue": queue,
        "prompt_resume": False,
    }

    owner.engine.current_path = "S01E02.mp4"
    owner.queue_index = 1
    owner._find_queue_index_for_current_media = lambda: 1
    KraiMainWindow.play_previous(owner)
    assert loaded[-1][0] == queue[0]


def test_natural_video_episode_end_uses_same_next_episode_path():
    queue = [
        {"file_path": "S01E01.mp4", "media_type": "video"},
        {"file_path": "S01E02.mp4", "media_type": "video"},
    ]
    next_calls = []
    owner = SimpleNamespace(
        engine=SimpleNamespace(
            crossfade_active=False,
            current_path="S01E01.mp4",
            current_media_info={"media_type": "video"},
        ),
        repeat_mode="off",
        shuffle_enabled=False,
        play_queue=queue,
        queue_index=0,
        _last_auto_advanced_path=None,
        db=SimpleNamespace(get_setting=lambda key, default="0": "1"),
        _find_queue_index_for_current_media=lambda: 0,
        play_next=lambda: next_calls.append("next"),
    )

    KraiMainWindow._handle_track_finished(owner, "S01E01.mp4")

    assert next_calls == ["next"]
    assert owner.queue_index == 0


def test_switching_tabs_safely_exits_fullscreen_and_allows_video_return():
    class PageStack:
        def setCurrentIndex(self, index):
            self.index = index

    class Widget:
        def setVisible(self, _visible):
            pass

    class Label:
        def setText(self, _value):
            pass

    exits = []
    scheduled_layout_syncs = []
    owner = SimpleNamespace(
        _is_fullscreen=True,
        _current_page_key="video",
        _visualizer_fullscreen=False,
        _music_view_dirty=False,
        _video_page_layout_sync_generation=0,
        _populate_playlists_list=lambda: None,
        _schedule_video_page_layout_sync=lambda: scheduled_layout_syncs.append("sync"),
        _invalidate_video_output_rebind=lambda: 1,
        _capture_tab_playback_state=lambda _tab: None,
        engine=SimpleNamespace(
            current_media_info={"media_type": "video"},
        ),
        pages=PageStack(),
        transport_bar=Widget(),
        search_input=Widget(),
        sort_combo=Widget(),
        page_header_lbl=Label(),
        nav_buttons={},
        _schedule_video_output_rebind=lambda: None,
    )

    def exit_fullscreen():
        exits.append("exit")
        owner._is_fullscreen = False

    owner.exit_fullscreen = exit_fullscreen

    KraiMainWindow.switch_page(owner, "music", restore_playback=False)
    assert owner._is_fullscreen is False
    assert owner.pages.index == 1
    assert owner._current_page_key == "music"
    assert exits == ["exit"]

    KraiMainWindow.switch_page(owner, "video", restore_playback=False)
    assert owner._is_fullscreen is False
    assert owner.pages.index == 0
    assert owner._current_page_key == "video"
    assert exits == ["exit"]
    assert scheduled_layout_syncs == ["sync"]


def test_fullscreen_stays_full_size_during_twenty_video_episode_changes(
    monkeypatch, tmp_path
):
    from PySide6.QtWidgets import QMainWindow, QVBoxLayout, QWidget
    from krai_player.ui.main_window import VideoSurface

    app = _ensure_qt_application()
    host = QMainWindow()
    host.resize(1280, 720)
    page = QWidget()
    layout = QVBoxLayout(page)
    layout.setContentsMargins(0, 0, 0, 0)
    surface = VideoSurface(lambda: None, parent=page)
    surface.setMinimumSize(0, 0)
    layout.addWidget(surface)
    host.setCentralWidget(page)
    host.show()
    app.processEvents()

    surface_hwnd = int(surface.winId())
    assert surface_hwnd > 0
    player = FakeVideoPlayer()
    engine = make_engine(monkeypatch, player)
    engine.video_widget_id = surface_hwnd
    engine.instance = SimpleNamespace(media_new=lambda path: path, release=lambda: None)
    engine._apply_equalizer = lambda: None
    engine._autodetect_external_subtitle = lambda _path: None
    monkeypatch.setattr(
        "krai_player.core.engine.QTimer.singleShot",
        lambda *_args: None,
    )

    episode_paths = []
    for index in range(1, 6):
        path = tmp_path / f"S02E{index:02d}.mp4"
        path.write_bytes(b"test media placeholder")
        episode_paths.append(str(path))
    sequence = (
        episode_paths
        + list(reversed(episode_paths[:-1]))
        + episode_paths[1:]
        + [episode_paths[0]]
    ) * 2

    host.showFullScreen()
    app.processEvents()
    layout.activate()
    app.processEvents()
    assert surface.geometry() == page.rect()

    for cycle, path in enumerate(sequence, start=1):
        player.calls.clear()
        engine.load_and_play(path, {"media_type": "video", "title": path})
        app.processEvents()
        layout.activate()

        assert player.calls == [
            ("media", path),
            ("hwnd", surface_hwnd),
            ("play",),
        ], f"episode handoff {cycle} did not rebind the current HWND"
        assert int(surface.winId()) == surface_hwnd
        assert engine.video_widget_id == surface_hwnd
        assert surface.geometry() == page.rect(), (
            f"episode handoff {cycle} left a partial fullscreen surface: "
            f"surface={surface.geometry().getRect()}, page={page.rect().getRect()}"
        )

    host.showNormal()
    app.processEvents()
    layout.activate()
    host.hide()
    host.deleteLater()
    app.processEvents()
    engine.release()


def test_fullscreen_remains_open_when_playing_the_next_video_episode():
    class PageStack:
        def setCurrentIndex(self, index):
            self.index = index

    class Widget:
        def setVisible(self, _visible):
            pass

    class Label:
        def setText(self, _value):
            pass

    exits = []
    owner = SimpleNamespace(
        _is_fullscreen=True,
        _current_page_key="video",
        _visualizer_fullscreen=False,
        _music_view_dirty=False,
        _video_page_layout_sync_generation=0,
        _schedule_video_page_layout_sync=lambda: None,
        _invalidate_video_output_rebind=lambda: 1,
        engine=SimpleNamespace(
            current_media_info={"media_type": "video"},
        ),
        pages=PageStack(),
        transport_bar=Widget(),
        search_input=Widget(),
        sort_combo=Widget(),
        page_header_lbl=Label(),
        nav_buttons={},
        _schedule_video_output_rebind=lambda: None,
        exit_fullscreen=lambda: exits.append("exit"),
    )

    KraiMainWindow.switch_page(owner, "video", restore_playback=False)

    assert owner._is_fullscreen is True
    assert owner.pages.index == 0
    assert owner._current_page_key == "video"
    assert exits == []



def test_main_window_state_change_restores_fullscreen_controls_20_times():
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QMainWindow, QWidget
    from PySide6.QtTest import QTest

    app = _ensure_qt_application()

    class MainWindowHarness(KraiMainWindow):
        def __init__(self):
            QMainWindow.__init__(self)
            self._is_fullscreen = True
            self._fullscreen_window = None
            self._simulated_minimized = False

        def isMinimized(self):
            return self._simulated_minimized

    owner = MainWindowHarness()
    owner.resize(1280, 720)
    controller = FullscreenWindow(
        lambda: None, parent=owner, transparent_overlay=True
    )
    controller.setGeometry(0, 0, 1280, 720)
    overlay = QWidget()
    controller.set_controls_overlay(overlay)
    owner._fullscreen_window = controller

    owner.show()
    controller.show()
    app.processEvents()
    controller.start_mouse_tracking()
    QTest.qWait(260)
    assert overlay.isVisible()

    for cycle in range(20):
        owner._simulated_minimized = True
        KraiMainWindow.changeEvent(
            owner, QEvent(QEvent.Type.WindowStateChange)
        )
        assert not overlay.isVisible(), f"overlay not suspended on minimize {cycle + 1}"
        assert not controller._cursor_poll_timer.isActive()
        assert not controller._hide_controls_timer.isActive()

        owner._simulated_minimized = False
        KraiMainWindow.changeEvent(
            owner, QEvent(QEvent.Type.WindowStateChange)
        )
        app.processEvents()
        assert controller.isVisible(), f"controller not restored on cycle {cycle + 1}"
        assert overlay.isVisible(), f"overlay not restored on cycle {cycle + 1}"
        assert controller._cursor_poll_timer.isActive()
        assert controller._hide_controls_timer.isActive()

    controller.stop_mouse_tracking()
    owner.hide()
    overlay.deleteLater()
    controller.deleteLater()
    owner.deleteLater()
    app.processEvents()


def test_video_page_first_show_syncs_both_action_rows_and_rebinds_current_hwnd():
    from PySide6.QtWidgets import QBoxLayout, QFrame, QHBoxLayout, QMainWindow, QStackedWidget, QVBoxLayout, QWidget
    from krai_player.ui.main_window import VideoSurface

    app = _ensure_qt_application()
    host = QMainWindow()
    host.resize(1080, 680)
    root = QWidget()
    root_layout = QVBoxLayout(root)
    root_layout.setContentsMargins(0, 0, 0, 0)
    main_content = QWidget()
    main_layout = QVBoxLayout(main_content)
    main_layout.setContentsMargins(0, 0, 0, 0)
    right_layout = QVBoxLayout()
    pages = QStackedWidget()
    video_page = QWidget()
    video_layout = QVBoxLayout(video_page)
    surface = VideoSurface(lambda: None, parent=video_page)
    video_layout.addWidget(surface, 1)

    library = QFrame()
    library.setFixedWidth(340)
    library_actions = QHBoxLayout(library)
    library_actions.addWidget(QWidget())
    queue = QFrame()
    queue.setFixedWidth(340)
    queue_actions = QHBoxLayout(queue)
    queue_actions.addWidget(QWidget())
    video_layout.addWidget(library)
    video_layout.addWidget(queue)

    music_page = QWidget()
    pages.addWidget(video_page)
    pages.addWidget(music_page)
    right_layout.addWidget(pages)
    main_layout.addLayout(right_layout)
    root_layout.addWidget(main_content)
    host.setCentralWidget(root)

    bind_calls = []
    owner = KraiMainWindow.__new__(KraiMainWindow)
    QMainWindow.__init__(owner)
    owner.setCentralWidget(root)
    owner.main_content = main_content
    owner._right_col_layout = right_layout
    owner.pages = pages
    owner._video_page = video_page
    owner._video_page_layout = video_layout
    owner.video_surface = surface
    owner._video_library_panel = library
    owner._video_library_actions_layout = library_actions
    owner._video_queue_panel = queue
    owner._video_queue_actions_layout = queue_actions
    owner._current_page_key = "video"
    owner._is_fullscreen = False
    owner._shutdown_requested = False
    owner._video_page_layout_sync_generation = 0
    owner._video_output_rebind_generation = 0
    owner._visualizer_fullscreen = False
    owner.engine = SimpleNamespace(
        current_media_info={"media_type": "video"},
        current_path="C:/Videos/episode.mp4",
        video_widget_id=0,
        set_video_output=lambda hwnd, force=False: (
            bind_calls.append((int(hwnd), bool(force))) or True
        ),
    )

    host.show()
    app.processEvents()
    owner._sync_video_page_layout()
    app.processEvents()

    hwnd = int(surface.winId())
    assert hwnd > 0
    assert library_actions.direction() == QBoxLayout.TopToBottom
    assert queue_actions.direction() == QBoxLayout.TopToBottom
    assert bind_calls[-1] == (hwnd, True)
    assert surface.parentWidget() is video_page

    # A page round-trip must reapply the same native target even when Qt
    # preserves its numeric HWND.
    pages.setCurrentIndex(1)
    owner._current_page_key = "music"
    owner._video_page_layout_sync_generation += 1
    pages.setCurrentIndex(0)
    owner._current_page_key = "video"
    owner._schedule_video_page_layout_sync()
    app.processEvents()
    assert int(surface.winId()) == hwnd
    assert bind_calls[-1] == (hwnd, True)

    owner.hide()
    owner.deleteLater()
    host.deleteLater()
    app.processEvents()


def test_video_page_and_music_equalizer_have_disjoint_widget_ownership():
    from PySide6.QtWidgets import QMainWindow, QStackedWidget
    from krai_player.ui.main_window import NeonVisualizerWidget

    app = _ensure_qt_application()

    class Settings:
        def get_setting(self, key, default=None):
            return default

        def set_setting(self, _key, _value):
            pass

    owner = KraiMainWindow.__new__(KraiMainWindow)
    QMainWindow.__init__(owner)
    owner.db = Settings()
    owner._visualizer_fullscreen = False

    class BuildEngine:
        current_media_info = {}
        current_path = ""

        def __getattr__(self, _name):
            return lambda *_args, **_kwargs: None

    owner.engine = BuildEngine()
    owner._current_page_key = "video"
    owner._shutdown_requested = False
    owner._is_fullscreen = False
    owner._video_page_layout_sync_generation = 0
    video_page = owner._build_video_page()
    music_page = owner._build_music_page()
    stack = QStackedWidget(owner)
    stack.addWidget(video_page)
    stack.addWidget(music_page)
    owner.setCentralWidget(stack)
    owner._video_page = video_page
    owner._music_page = music_page

    assert video_page.objectName() == "VideoPage"
    assert video_page.findChild(NeonVisualizerWidget) is None
    assert owner.visualizer.parentWidget() is owner._visualizer_host
    assert owner._visualizer_host.isAncestorOf(owner.visualizer)
    assert music_page.isAncestorOf(owner._visualizer_host)
    assert music_page.isAncestorOf(owner.music_list)

    owner.resize(1180, 760)
    owner.show()
    stack.setCurrentIndex(0)
    app.processEvents()
    assert owner._video_page_layout_sync_generation >= 1, (
        "MainWindow.showEvent did not schedule first-show Video page layout sync"
    )
    assert hasattr(owner, "_video_queue_actions_layout")
    assert video_page.isVisible()
    assert not music_page.isVisible()
    assert video_page.findChild(NeonVisualizerWidget) is None

    stack.setCurrentIndex(1)
    app.processEvents()
    assert music_page.isVisible()
    assert owner.music_list.isVisible()

    owner.hide()
    owner.deleteLater()
    app.processEvents()


def test_switching_to_video_closes_music_visualizer_fullscreen_before_page_change():
    class PageStack:
        def setCurrentIndex(self, index):
            self.index = index

    class Widget:
        def setVisible(self, _visible):
            pass

    class Label:
        def setText(self, _value):
            pass

    events = []
    owner = SimpleNamespace(
        _is_fullscreen=False,
        _visualizer_fullscreen=True,
        _current_page_key="music",
        _music_view_dirty=False,
        _video_page_layout_sync_generation=0,
        _invalidate_video_output_rebind=lambda: 1,
        _capture_tab_playback_state=lambda tab: events.append(("capture", tab)),
        engine=SimpleNamespace(current_media_info={"media_type": "audio"}),
        pages=PageStack(),
        transport_bar=Widget(),
        search_input=Widget(),
        sort_combo=Widget(),
        page_header_lbl=Label(),
        nav_buttons={},
        _schedule_video_page_layout_sync=lambda: events.append(("video-layout-sync",)),
    )

    def exit_visualizer_fullscreen():
        events.append(("exit-visualizer", owner.pages.index if hasattr(owner.pages, "index") else None))
        owner._visualizer_fullscreen = False

    owner.exit_visualizer_fullscreen = exit_visualizer_fullscreen
    owner._restore_tab_playback_state = lambda tab: events.append(("restore", tab))

    KraiMainWindow.switch_page(owner, "video", restore_playback=True)

    assert owner._visualizer_fullscreen is False
    assert owner.pages.index == 0
    assert events[0][0] == "exit-visualizer"
    assert ("capture", "music") in events
    assert ("restore", "video") in events
    assert events[-1] == ("video-layout-sync",)



def test_iptv_fullscreen_layout_sync_activates_outer_to_inner_and_binds_once():
    class FakeLayout:
        def __init__(self):
            self.calls = 0

        def activate(self):
            self.calls += 1
            return True

    class FakeSurface:
        def __init__(self):
            self.visible = False
            self.update_calls = 0
            self.raise_calls = 0

        def updateGeometry(self):
            self.update_calls += 1

        def isVisible(self):
            return self.visible

        def show(self):
            self.visible = True

        def raise_(self):
            self.raise_calls += 1

    class FakePage:
        def __init__(self, layout):
            self._layout = layout

        def layout(self):
            return self._layout

    class FakeOwner:
        def __init__(self):
            self._shutdown_requested = False
            self._current_page_key = "iptv"
            self._iptv_layout_sync_generation = 5
            self._iptv_layout_sync_pending = True
            self.iptv_video_surface = FakeSurface()
            self.outer = FakeLayout()
            self.inner = FakeLayout()
            self.right = FakeLayout()
            self.pages = FakeLayout()
            self.page_layout = FakeLayout()
            self.main_content = FakePage(self.inner)
            self._iptv_page = FakePage(self.page_layout)
            self.binds = []
            self.snapshots = []

        def centralWidget(self):
            return self.outer

        def _bind_iptv_video_output(self, force=True):
            self.binds.append(bool(force))
            return True

        def _log_fullscreen_geometry_snapshot(self, *args):
            self.snapshots.append(args[0])

    owner = FakeOwner()
    owner._right_col_layout = owner.right

    assert KraiMainWindow._sync_iptv_fullscreen_layout(owner, 5, force=True) is True
    assert owner._iptv_layout_sync_pending is False
    assert owner.outer.calls == 1
    assert owner.inner.calls == 1
    assert owner.right.calls == 1
    assert owner.pages.calls == 1
    assert owner.page_layout.calls == 1
    assert owner.iptv_video_surface.update_calls == 1
    assert owner.iptv_video_surface.visible is True
    assert owner.iptv_video_surface.raise_calls == 1
    assert owner.binds == [True]
    assert owner.snapshots == ["iptv-layout-settled"]


def test_iptv_fullscreen_layout_sync_rejects_stale_generation_before_touching_surface():
    class FakeSurface:
        def updateGeometry(self):
            raise AssertionError("stale fullscreen callback touched the VideoSurface")

    owner = SimpleNamespace(
        _iptv_layout_sync_generation=9,
        _iptv_layout_sync_pending=True,
        _shutdown_requested=False,
        _current_page_key="iptv",
        iptv_video_surface=FakeSurface(),
    )

    assert KraiMainWindow._sync_iptv_fullscreen_layout(owner, 8, force=True) is False
    assert owner._iptv_layout_sync_pending is True



def test_main_window_fullscreen_enter_exit_restores_video_library_after_20_cycles(monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QFrame, QHBoxLayout, QMainWindow, QStackedWidget, QVBoxLayout, QWidget, QSizePolicy
    from krai_player.ui import main_window as ui_module
    from krai_player.ui.main_window import VideoSurface

    app = _ensure_qt_application()

    class FakeFullscreenWindow(QWidget):
        def __init__(self, exit_callback, volume_callback=None, parent=None, transparent_overlay=False):
            super().__init__(parent, Qt.Window)
            self.exit_callback = exit_callback
            self.overlay = None
            self.tracking = False

        def set_controls_overlay(self, overlay):
            self.overlay = overlay

        def start_mouse_tracking(self):
            self.tracking = True

        def stop_mouse_tracking(self):
            self.tracking = False

        def _position_controls_overlay(self):
            return None

    monkeypatch.setattr(ui_module, "FullscreenWindow", FakeFullscreenWindow)

    host = QMainWindow()
    host.resize(1280, 720)
    central = QWidget(host)
    root = QVBoxLayout(central)
    main_content = QWidget(central)
    root.addWidget(main_content)
    right_layout = QVBoxLayout(main_content)
    chrome = [QWidget(main_content) for _ in range(6)]
    for widget in chrome:
        right_layout.addWidget(widget)
    pages = QStackedWidget(main_content)
    right_layout.addWidget(pages, 1)

    video_page = QWidget()
    video_layout = QVBoxLayout(video_page)
    surface = VideoSurface(lambda: None, parent=video_page)
    surface.setMinimumSize(0, 220)
    surface.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
    seek_panel = QFrame(video_page)
    seek_panel.setFixedHeight(42)
    tools_panel = QFrame(video_page)
    lists_container = QFrame(video_page)
    lists_container.setObjectName("VideoListsContainer")
    lists_layout = QHBoxLayout(lists_container)
    library_panel = QFrame(lists_container)
    queue_panel = QFrame(lists_container)
    library_panel.setMinimumHeight(190)
    queue_panel.setMinimumHeight(190)
    lists_layout.addWidget(library_panel)
    lists_layout.addWidget(queue_panel)
    video_layout.addWidget(surface, 3)
    video_layout.addWidget(seek_panel)
    video_layout.addWidget(tools_panel)
    video_layout.addWidget(lists_container, 2)
    pages.addWidget(video_page)
    host.setCentralWidget(central)

    bind_calls = []
    engine = SimpleNamespace(
        current_path="sample.mp4",
        current_media_info={"media_type": "video"},
        video_widget_id=0,
        player=SimpleNamespace(has_vout=lambda: True),
        set_video_output=lambda hwnd, force=False: bind_calls.append((int(hwnd), bool(force))) or True,
    )
    host.engine = engine
    host.video_surface = surface
    host.pages = pages
    host.main_content = main_content
    host._right_col_layout = right_layout
    host._video_page = video_page
    host._video_page_layout = video_layout
    host._video_lists_layout = lists_layout
    host._video_lists_container = lists_container
    host.sidebar = chrome[0]
    host.page_header_lbl = chrome[1]
    host.scan_status_lbl = chrome[2]
    host.search_input = chrome[3]
    host.sort_combo = chrome[4]
    host.transport_bar = chrome[5]
    host.video_seek_panel = seek_panel
    host._video_tools_panel = tools_panel
    host._is_fullscreen = False
    host._iptv_fullscreen = False
    host._visualizer_fullscreen = False
    host._current_page_key = "video"
    host._video_geometry_sync_pending = False
    host._video_output_rebind_generation = 0
    host._shutdown_requested = False
    host._log_fullscreen_geometry_snapshot = lambda *_args: None
    host.handle_media_key = lambda *_args: None
    host._build_fullscreen_controls = lambda parent: QWidget(parent)
    host._queue_fullscreen_video_geometry_sync = lambda: None
    host._schedule_video_page_layout_sync = lambda: video_layout.activate()
    host._invalidate_video_output_rebind = lambda: None

    host.show()
    app.processEvents()
    original_parent = surface.parentWidget()
    original_hwnd = int(surface.winId())
    assert lists_container.isVisible()
    assert original_hwnd > 0

    for cycle in range(20):
        windowed_surface_rect = surface.geometry()
        KraiMainWindow.toggle_fullscreen(host)
        app.processEvents()
        right_layout.activate()
        video_layout.activate()
        app.processEvents()

        assert host._is_fullscreen is True, f"fullscreen flag, cycle {cycle + 1}"
        assert lists_container.isHidden(), f"list row visible in fullscreen, cycle {cycle + 1}"
        assert surface.geometry() == video_page.rect(), (
            f"fullscreen surface, cycle {cycle + 1}: "
            f"{surface.geometry().getRect()} != {video_page.rect().getRect()}"
        )
        assert surface.parentWidget() is original_parent
        assert int(surface.winId()) == original_hwnd
        assert engine.video_widget_id in (0, original_hwnd)

        KraiMainWindow.exit_fullscreen(host)
        app.processEvents()
        right_layout.activate()
        video_layout.activate()
        app.processEvents()

        assert host._is_fullscreen is False, f"fullscreen flag not reset, cycle {cycle + 1}"
        assert lists_container.isVisible(), f"list row not restored, cycle {cycle + 1}"
        assert surface.parentWidget() is original_parent
        assert int(surface.winId()) == original_hwnd
        assert surface.geometry() == windowed_surface_rect, (
            f"windowed surface geometry drifted in cycle {cycle + 1}: "
            f"{surface.geometry().getRect()} != {windowed_surface_rect.getRect()}"
        )
        assert library_panel.isVisible() and queue_panel.isVisible()

    assert len(bind_calls) == 0  # same HWND retained; no unnecessary native rebinding
    host.hide()
    host.deleteLater()
    app.processEvents()



def test_fullscreen_geometry_snapshot_logs_widget_layout_hwnd_and_monitor_dpi(caplog):
    import logging
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QMainWindow, QVBoxLayout, QWidget

    app = _ensure_qt_application()
    host = QMainWindow()
    central = QWidget(host)
    host.setCentralWidget(central)
    layout = QVBoxLayout(central)
    page = QWidget(central)
    page.setObjectName("VideoPage")
    surface = QWidget(page)
    surface.setObjectName("VideoSurface")
    page_layout = QVBoxLayout(page)
    page_layout.addWidget(surface)
    layout.addWidget(page)
    surface.setAttribute(Qt.WA_NativeWindow, True)

    host.engine = SimpleNamespace(
        current_path="snapshot-test.mp4",
        video_widget_id=int(surface.winId()),
        player=SimpleNamespace(has_vout=lambda: True),
    )
    host.main_content = central
    host.pages = SimpleNamespace(objectName=lambda: "MainPageStack")
    host._video_page_layout = page_layout
    host._right_col_layout = layout

    host.show()
    app.processEvents()
    with caplog.at_level(logging.INFO):
        KraiMainWindow._log_fullscreen_geometry_snapshot(
            host, "test-snapshot", surface, page
        )

    message = "\n".join(record.getMessage() for record in caplog.records)
    assert "Fullscreen geometry snapshot" in message
    assert "surface_parent_chain" in message
    assert "libvlc" in message
    assert "snapshot-test.mp4" in message
    assert "screen" in message
    assert "dpr" in message
    assert "VideoListsContainer" in message or "video_lists_container" in message

    host.hide()
    host.deleteLater()
    app.processEvents()


def test_screen_change_repositions_fullscreen_overlay_and_schedules_video_sync():
    from types import SimpleNamespace
    from PySide6.QtCore import QRect

    class FakeScreen:
        def name(self):
            return "Secondary"

        def geometry(self):
            return QRect(1920, 0, 2560, 1440)

        def availableGeometry(self):
            return QRect(1920, 0, 2560, 1400)

        def devicePixelRatio(self):
            return 1.5

        def logicalDotsPerInch(self):
            return 144.0

    class FakeOverlay:
        def __init__(self):
            self.geometry = None
            self.position_calls = 0

        def setGeometry(self, value):
            self.geometry = value

        def _position_controls_overlay(self):
            self.position_calls += 1

    overlay = FakeOverlay()
    scheduled = []
    owner = SimpleNamespace(
        _is_fullscreen=True,
        _iptv_fullscreen=False,
        _fullscreen_window=overlay,
        _iptv_fullscreen_window=None,
        video_surface=SimpleNamespace(),
        _video_page=SimpleNamespace(),
        _queue_fullscreen_video_geometry_sync=lambda: scheduled.append("video"),
        _log_fullscreen_geometry_snapshot=lambda phase, *_args: scheduled.append(phase),
    )

    KraiMainWindow._on_main_window_screen_changed(owner, FakeScreen())

    assert overlay.geometry.getRect() == (1920, 0, 2560, 1440)
    assert overlay.position_calls == 1
    assert scheduled == ["video", "screen-changed"]
