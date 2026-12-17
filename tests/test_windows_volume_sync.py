from types import SimpleNamespace

from krai_player.ui.main_window import (
    FullscreenInputEventFilter,
    WindowsMasterVolume,
    _decode_native_media_command,
)


class FakeEndpoint:
    def __init__(self, volume=0.5, muted=False):
        self.volume = volume
        self.muted = muted

    def GetMasterVolumeLevelScalar(self):
        return self.volume

    def SetMasterVolumeLevelScalar(self, value, _context):
        self.volume = float(value)

    def GetMute(self):
        return self.muted

    def SetMute(self, muted, _context):
        self.muted = bool(muted)


def test_windows_master_volume_adapter_still_reads_and_writes_endpoint():
    endpoint = FakeEndpoint(volume=0.42, muted=False)
    adapter = WindowsMasterVolume.__new__(WindowsMasterVolume)
    adapter._endpoint = endpoint

    assert adapter.get_muted() is False
    assert adapter.set_muted(True) is True
    assert adapter.get_muted() is True
    assert adapter.get_percent() == 42
    assert adapter.set_muted(False) is False
    assert adapter.get_muted() is False


def test_windows_master_volume_adapter_refreshes_default_device_reference(monkeypatch):
    first = SimpleNamespace(id="device-a", EndpointVolume=FakeEndpoint(0.3))
    second = SimpleNamespace(id="device-b", EndpointVolume=FakeEndpoint(0.7))
    adapter = WindowsMasterVolume.__new__(WindowsMasterVolume)
    adapter._device = first
    adapter._device_id = first.id
    adapter._endpoint = first.EndpointVolume

    class FakeAudioUtilities:
        @staticmethod
        def GetSpeakers():
            return second

    monkeypatch.setattr("krai_player.ui.main_window.AudioUtilities", FakeAudioUtilities)
    adapter.refresh_endpoint()

    assert adapter._device_id == "device-b"
    assert adapter.get_percent() == 70


def test_wm_appcommand_volume_keys_decode_to_mute_and_two_percent_steps():
    assert _decode_native_media_command(0x0319, 0, 8 << 16) == "mute"
    assert _decode_native_media_command(0x0319, 0, 9 << 16) == -2
    assert _decode_native_media_command(0x0319, 0, 10 << 16) == 2


def test_vk_volume_keys_decode_to_mute_and_two_percent_steps():
    assert _decode_native_media_command(0x0100, 0xAD, 0) == "mute"
    assert _decode_native_media_command(0x0100, 0xAE, 0) == -2
    assert _decode_native_media_command(0x0100, 0xAF, 0) == 2


def test_volume_keydown_auto_repeat_is_ignored():
    repeat_lparam = 1 << 30
    assert _decode_native_media_command(0x0100, 0xAF, repeat_lparam) is None
    assert _decode_native_media_command(0x0104, 0xAE, repeat_lparam) is None


def test_global_native_filter_consumes_wm_appcommand_before_windows_endpoint(monkeypatch):
    calls = []
    owner = SimpleNamespace(
        handle_media_key=lambda command: calls.append(command),
        _fullscreen_window=None,
    )
    message = SimpleNamespace(
        message=0x0319,
        wParam=0,
        lParam=10 << 16,
        hwnd=0,
    )
    monkeypatch.setattr("krai_player.ui.main_window.sys.platform", "win32")
    monkeypatch.setattr(
        "krai_player.ui.main_window._read_native_message",
        lambda _message: message,
    )

    event_filter = FullscreenInputEventFilter(owner)
    result = event_filter.nativeEventFilter("windows_generic_MSG", 123)

    assert result == (True, 0)
    assert calls == [2]
    # Returning handled prevents the default Windows endpoint from receiving
    # a second Volume Up action.


def test_global_native_filter_handles_volume_mute_without_touching_system_gain(monkeypatch):
    calls = []
    owner = SimpleNamespace(
        handle_media_key=lambda command: calls.append(command),
        _fullscreen_window=None,
    )
    message = SimpleNamespace(
        message=0x0319,
        wParam=0,
        lParam=8 << 16,
        hwnd=0,
    )
    monkeypatch.setattr("krai_player.ui.main_window.sys.platform", "win32")
    monkeypatch.setattr(
        "krai_player.ui.main_window._read_native_message",
        lambda _message: message,
    )

    event_filter = FullscreenInputEventFilter(owner)
    assert event_filter.nativeEventFilter("windows_generic_MSG", 123) == (True, 0)
    assert calls == ["mute"]


def test_global_native_filter_suppresses_vk_volume_key_repeat(monkeypatch):
    calls = []
    owner = SimpleNamespace(
        handle_media_key=lambda command: calls.append(command),
        _fullscreen_window=None,
    )
    message = SimpleNamespace(
        message=0x0100,
        wParam=0xAF,
        lParam=1 << 30,
        hwnd=0,
    )
    monkeypatch.setattr("krai_player.ui.main_window.sys.platform", "win32")
    monkeypatch.setattr(
        "krai_player.ui.main_window._read_native_message",
        lambda _message: message,
    )

    event_filter = FullscreenInputEventFilter(owner)
    result = event_filter.nativeEventFilter("windows_generic_MSG", 123)

    assert result == (True, 0)
    assert calls == []



def test_paired_wm_appcommand_and_vk_volume_messages_only_apply_once(monkeypatch):
    calls = []
    owner = SimpleNamespace(
        handle_media_key=lambda command: calls.append(command),
        _fullscreen_window=None,
    )
    message = SimpleNamespace(
        message=0x0319,
        wParam=0,
        lParam=10 << 16,
        hwnd=0,
        time=5000,
    )
    monkeypatch.setattr("krai_player.ui.main_window.sys.platform", "win32")
    monkeypatch.setattr(
        "krai_player.ui.main_window._read_native_message",
        lambda _message: message,
    )
    event_filter = FullscreenInputEventFilter(owner)

    # Some keyboard/driver stacks report both the APPCOMMAND and VK forms
    # for the same physical press. They must not make two volume changes.
    assert event_filter.nativeEventFilter("windows_generic_MSG", 1) == (True, 0)
    message.message = 0x0100
    message.wParam = 0xAF
    message.lParam = 0
    assert event_filter.nativeEventFilter("windows_generic_MSG", 2) == (True, 0)
    assert calls == [2]

    # A distinct press with a later MSG timestamp remains actionable.
    message.message = 0x0319
    message.wParam = 0
    message.lParam = 10 << 16
    message.time = 5050
    assert event_filter.nativeEventFilter("windows_generic_MSG", 3) == (True, 0)
    assert calls == [2, 2]
