from krai_player.ui.main_window import KraiMainWindow


class _FakeFocus:
    def __init__(self, class_name):
        self.class_name = class_name

    def inherits(self, class_name):
        return self.class_name == class_name


class _ShortcutHost:
    def __init__(self, focus=None):
        self._focus = focus
        self.actions = []

    def focusWidget(self):
        return self._focus

    def play_next(self):
        self.actions.append("next")

    def play_previous(self):
        self.actions.append("previous")


def test_navigation_shortcuts_trigger_when_no_text_editor_has_focus():
    host = _ShortcutHost()
    KraiMainWindow._handle_navigation_shortcut(host, True)
    KraiMainWindow._handle_navigation_shortcut(host, False)
    assert host.actions == ["next", "previous"]


def test_navigation_shortcuts_do_not_steal_text_input():
    for editor in ("QLineEdit", "QTextEdit", "QPlainTextEdit"):
        host = _ShortcutHost(_FakeFocus(editor))
        KraiMainWindow._handle_navigation_shortcut(host, True)
        KraiMainWindow._handle_navigation_shortcut(host, False)
        assert host.actions == []



def test_native_wm_appcommand_media_keys_map_to_shared_player_commands(monkeypatch):
    from types import SimpleNamespace
    from krai_player.ui import main_window

    cases = (
        (11, "next"),
        (12, "previous"),
        (13, "stop"),
        (14, "toggle"),
    )
    for app_command, expected in cases:
        message = SimpleNamespace(
            message=0x0319,
            wParam=0,
            lParam=app_command << 16,
        )
        monkeypatch.setattr(
            main_window,
            "_read_native_message",
            lambda _pointer, item=message: item,
        )
        assert main_window._native_media_volume_command(1) == expected


def test_native_media_virtual_keys_map_to_shared_player_commands(monkeypatch):
    from types import SimpleNamespace
    from krai_player.ui import main_window

    cases = (
        (0xB0, "next"),
        (0xB1, "previous"),
        (0xB2, "stop"),
        (0xB3, "toggle"),
    )
    for virtual_key, expected in cases:
        message = SimpleNamespace(
            message=0x0100,
            wParam=virtual_key,
            lParam=0,
        )
        monkeypatch.setattr(
            main_window,
            "_read_native_message",
            lambda _pointer, item=message: item,
        )
        assert main_window._native_media_volume_command(1) == expected


def test_repeated_media_keydown_and_windows_volume_commands_are_not_intercepted(monkeypatch):
    from types import SimpleNamespace
    from krai_player.ui import main_window

    repeated = SimpleNamespace(
        message=0x0100, wParam=0xB0, lParam=(1 << 30)
    )
    monkeypatch.setattr(main_window, "_read_native_message", lambda _pointer: repeated)
    assert main_window._native_media_volume_command(1) is None

    # APPCOMMAND_VOLUME_MUTE / DOWN / UP are routed to KRAI's one LibVLC gain stage.
    for app_command, expected in ((8, "mute"), (9, -2), (10, 2)):
        message = SimpleNamespace(
            message=0x0319, wParam=0, lParam=app_command << 16
        )
        monkeypatch.setattr(
            main_window,
            "_read_native_message",
            lambda _pointer, item=message: item,
        )
        assert main_window._native_media_volume_command(1) == expected


def test_handle_media_keys_dispatch_to_the_existing_player_queue():
    from types import SimpleNamespace
    from krai_player.ui.main_window import KraiMainWindow

    calls = []
    host = SimpleNamespace(
        engine=SimpleNamespace(
            toggle_play_pause=lambda: calls.append("toggle"),
            stop=lambda: calls.append("stop"),
        ),
        play_next=lambda: calls.append("next"),
        play_previous=lambda: calls.append("previous"),
    )
    for command in ("toggle", "next", "previous", "stop"):
        KraiMainWindow.handle_media_key(host, command)

    assert calls == ["toggle", "next", "previous", "stop"]


def test_configurable_shortcuts_accept_the_default_bindings():
    from PySide6.QtGui import QKeySequence
    from krai_player.ui.main_window import (
        DEFAULT_CONFIGURABLE_SHORTCUTS, validate_shortcut_bindings,
    )

    valid, error = validate_shortcut_bindings({
        action: QKeySequence(value)
        for action, value in DEFAULT_CONFIGURABLE_SHORTCUTS.items()
    })

    assert valid
    assert error == ""


def test_configurable_shortcuts_reject_empty_bindings():
    from PySide6.QtGui import QKeySequence
    from krai_player.ui.main_window import validate_shortcut_bindings

    valid, error = validate_shortcut_bindings({
        "play_pause": QKeySequence("Space"),
        "next_track": QKeySequence(),
        "previous_track": QKeySequence("P"),
        "mute": QKeySequence("M"),
    })

    assert not valid
    assert "Следующий трек" in error


def test_configurable_shortcuts_reject_duplicate_combinations():
    from PySide6.QtGui import QKeySequence
    from krai_player.ui.main_window import validate_shortcut_bindings

    valid, error = validate_shortcut_bindings({
        "play_pause": QKeySequence("Ctrl+Alt+1"),
        "next_track": QKeySequence("Ctrl+Alt+1"),
        "previous_track": QKeySequence("P"),
        "mute": QKeySequence("M"),
    })

    assert not valid
    assert "уже назначено" in error


def test_configurable_shortcuts_reject_reserved_windows_and_player_keys():
    from PySide6.QtGui import QKeySequence
    from krai_player.ui.main_window import validate_shortcut_bindings

    for reserved in ("Alt+Tab", "Alt+F4", "Ctrl+Shift+Esc", "Ctrl+Right", "Escape"):
        valid, error = validate_shortcut_bindings({
            "play_pause": QKeySequence(reserved),
            "next_track": QKeySequence("N"),
            "previous_track": QKeySequence("P"),
            "mute": QKeySequence("M"),
        })
        assert not valid, reserved
        assert "зарезервировано" in error, reserved


def test_save_configurable_shortcuts_persists_and_rebinds_only_valid_input():
    from types import SimpleNamespace
    from PySide6.QtGui import QKeySequence
    from krai_player.ui.main_window import KraiMainWindow

    saved = {}
    refresh_calls = []
    class FakeLabel:
        def setText(self, text):
            self.text = text
        def setStyleSheet(self, style):
            self.style = style
    class FakeEditor:
        def __init__(self, value):
            self.value = QKeySequence(value)
        def keySequence(self):
            return self.value

    host = SimpleNamespace(
        hotkey_editors={
            "play_pause": FakeEditor("Space"),
            "next_track": FakeEditor("Alt+N"),
            "previous_track": FakeEditor("Alt+P"),
            "mute": FakeEditor("Alt+M"),
        },
        db=SimpleNamespace(set_setting=lambda key, value: saved.__setitem__(key, value)),
        hotkey_status_lbl=FakeLabel(),
        _refresh_configurable_shortcuts=lambda: refresh_calls.append(True),
    )

    assert KraiMainWindow.save_configurable_shortcuts(host)
    assert saved == {
        "hotkey_play_pause": "Space",
        "hotkey_next_track": "Alt+N",
        "hotkey_previous_track": "Alt+P",
        "hotkey_mute": "Alt+M",
    }
    assert refresh_calls == [True]
    assert host.hotkey_status_lbl.text == "Сочетания сохранены."


def test_invalid_configurable_shortcuts_are_not_persisted():
    from types import SimpleNamespace
    from PySide6.QtGui import QKeySequence
    from krai_player.ui.main_window import KraiMainWindow

    writes = []
    class FakeLabel:
        def setText(self, text):
            self.text = text
        def setStyleSheet(self, style):
            self.style = style
    class FakeEditor:
        def __init__(self, value):
            self.value = QKeySequence(value)
        def keySequence(self):
            return self.value

    host = SimpleNamespace(
        hotkey_editors={
            "play_pause": FakeEditor("Space"),
            "next_track": FakeEditor("Space"),
            "previous_track": FakeEditor("P"),
            "mute": FakeEditor("M"),
        },
        db=SimpleNamespace(set_setting=lambda key, value: writes.append((key, value))),
        hotkey_status_lbl=FakeLabel(),
    )

    assert not KraiMainWindow.save_configurable_shortcuts(host)
    assert writes == []
    assert "уже назначено" in host.hotkey_status_lbl.text


def test_space_key_toggles_once_per_physical_press_even_with_key_repeat(monkeypatch):
    from types import SimpleNamespace
    from krai_player.ui import main_window

    toggles = []
    owner = SimpleNamespace(
        _fullscreen_window=None,
        _current_page_key="music",
        focusWidget=lambda: None,
        _handle_space_shortcut=lambda: toggles.append("toggle"),
        _should_capture_video_space=lambda: False,
    )
    event_filter = main_window.FullscreenInputEventFilter(owner)
    monkeypatch.setattr(main_window.sys, "platform", "win32")

    messages = [
        SimpleNamespace(message=0x0100, wParam=0x20, lParam=0),          # first down
        SimpleNamespace(message=0x0100, wParam=0x20, lParam=(1 << 30)), # autorepeat
        SimpleNamespace(message=0x0101, wParam=0x20, lParam=0),          # release
        SimpleNamespace(message=0x0100, wParam=0x20, lParam=0),          # second press
    ]
    for message in messages:
        monkeypatch.setattr(
            main_window, "_read_native_message",
            lambda _pointer, current=message: current,
        )
        event_filter.nativeEventFilter(b"windows_generic_MSG", object())

    assert toggles == ["toggle", "toggle"]
