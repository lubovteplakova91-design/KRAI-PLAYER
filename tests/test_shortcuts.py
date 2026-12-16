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
