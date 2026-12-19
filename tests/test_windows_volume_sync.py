from types import SimpleNamespace

from krai_player.ui.main_window import KraiMainWindow, WindowsMasterVolume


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


def test_windows_master_volume_reads_and_writes_endpoint_mute():
    endpoint = FakeEndpoint(volume=0.42, muted=False)
    adapter = WindowsMasterVolume.__new__(WindowsMasterVolume)
    adapter._endpoint = endpoint

    assert adapter.get_muted() is False
    assert adapter.set_muted(True) is True
    assert adapter.get_muted() is True
    assert adapter.get_percent() == 42
    assert adapter.set_muted(False) is False
    assert adapter.get_muted() is False


def test_windows_master_volume_refreshes_when_default_device_changes(monkeypatch):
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


def test_external_windows_mute_is_mirrored_without_changing_volume():
    endpoint = FakeEndpoint(volume=0.63, muted=True)
    volume = SimpleNamespace(
        refresh_endpoint=lambda: None,
        get_percent=lambda: round(endpoint.volume * 100),
        get_muted=lambda: endpoint.muted,
    )
    engine_state = {"muted": False, "volume_calls": []}
    engine = SimpleNamespace(
        is_muted=lambda: engine_state["muted"],
        set_mute=lambda value: engine_state.update(muted=bool(value)),
        set_volume=lambda value: engine_state["volume_calls"].append(value),
    )
    owner = SimpleNamespace(
        _windows_volume=volume,
        vol_slider=SimpleNamespace(value=lambda: 63),
        engine=engine,
        db=SimpleNamespace(set_setting=lambda *_args: None),
        _last_windows_volume=63,
        _windows_engine_unity_set=True,
        _set_volume_widgets=lambda _value, **_kwargs: None,
        _sync_mute_buttons=lambda _muted: None,
    )

    KraiMainWindow._poll_windows_volume(owner)

    assert engine_state["muted"] is True
    assert engine_state["volume_calls"] == []
    assert endpoint.volume == 0.63


def test_application_mute_toggles_windows_and_libvlc_together():
    endpoint = FakeEndpoint(volume=0.8, muted=False)
    volume = SimpleNamespace(
        refresh_endpoint=lambda: None,
        get_muted=lambda: endpoint.muted,
        set_muted=lambda value: setattr(endpoint, "muted", bool(value)),
    )
    engine_state = {"muted": False}
    engine = SimpleNamespace(
        is_muted=lambda: engine_state["muted"],
        set_mute=lambda value: engine_state.update(muted=bool(value)),
    )
    owner = SimpleNamespace(
        _windows_volume=volume,
        engine=engine,
        _sync_mute_buttons=lambda _muted: None,
    )

    KraiMainWindow.toggle_mute(owner)

    assert endpoint.muted is True
    assert engine_state["muted"] is True


def test_volume_up_unmutes_windows_even_when_slider_value_cannot_increase():
    endpoint = FakeEndpoint(volume=1.0, muted=True)
    volume = SimpleNamespace(
        refresh_endpoint=lambda: None,
        get_percent=lambda: int(round(endpoint.volume * 100)),
        set_percent=lambda value: setattr(endpoint, "volume", float(value) / 100.0),
        get_muted=lambda: endpoint.muted,
        set_muted=lambda value: setattr(endpoint, "muted", bool(value)),
    )
    engine_state = {"muted": False}
    engine = SimpleNamespace(
        is_muted=lambda: engine_state["muted"],
        set_mute=lambda value: engine_state.update(muted=bool(value)),
    )
    slider = SimpleNamespace(value=lambda: 100, setValue=lambda _value: None)
    owner = SimpleNamespace(
        _windows_volume=volume,
        engine=engine,
        vol_slider=slider,
        _set_volume_widgets=lambda *_args, **_kwargs: None,
        db=SimpleNamespace(set_setting=lambda *_args: None),
        _last_windows_volume=100,
        _last_windows_muted=True,
        _windows_engine_unity_set=True,
        _sync_mute_buttons=lambda _muted: None,
        _show_fullscreen_volume_osd=lambda: None,
    )

    assert KraiMainWindow.handle_media_key(owner, 2) == 100
    assert endpoint.muted is False
    assert engine_state["muted"] is False
