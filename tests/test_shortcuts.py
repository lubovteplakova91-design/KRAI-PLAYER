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

    # APPCOMMAND_VOLUME_UP / DOWN / MUTE (8..10) stay with Windows Core Audio.
    for app_command in (8, 9, 10):
        message = SimpleNamespace(
            message=0x0319, wParam=0, lParam=app_command << 16
        )
        monkeypatch.setattr(
            main_window,
            "_read_native_message",
            lambda _pointer, item=message: item,
        )
        assert main_window._native_media_volume_command(1) is None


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
