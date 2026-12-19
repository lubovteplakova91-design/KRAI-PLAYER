from types import SimpleNamespace

import pytest

from krai_player.ui import main_window


class FakeComtypes:
    def __init__(self):
        self.calls = []

    def CoInitialize(self):
        self.calls.append("initialize")

    def CoUninitialize(self):
        self.calls.append("uninitialize")


class FakeEndpoint:
    pass


class FakeDevice:
    id = "default-device"
    EndpointVolume = FakeEndpoint()


def test_windows_master_volume_balances_com_initialize_on_close(monkeypatch):
    com = FakeComtypes()
    monkeypatch.setattr(main_window.platform, "system", lambda: "Windows")
    monkeypatch.setattr(main_window, "comtypes", com)
    monkeypatch.setattr(
        main_window, "AudioUtilities",
        SimpleNamespace(GetSpeakers=lambda: FakeDevice()),
    )

    volume = main_window.WindowsMasterVolume()
    assert com.calls == ["initialize"]
    assert volume._endpoint is not None

    volume.close()
    volume.close()

    assert com.calls == ["initialize", "uninitialize"]
    assert volume._endpoint is None
    assert volume._device is None


def test_windows_master_volume_cleans_com_when_endpoint_construction_fails(monkeypatch):
    com = FakeComtypes()
    monkeypatch.setattr(main_window.platform, "system", lambda: "Windows")
    monkeypatch.setattr(main_window, "comtypes", com)

    def fail_get_speakers():
        raise OSError("no default endpoint")

    monkeypatch.setattr(
        main_window, "AudioUtilities",
        SimpleNamespace(GetSpeakers=fail_get_speakers),
    )

    with pytest.raises(OSError, match="no default endpoint"):
        main_window.WindowsMasterVolume()

    assert com.calls == ["initialize", "uninitialize"]


def test_software_volume_fallback_closes_windows_endpoint():
    closed = []
    endpoint = SimpleNamespace(close=lambda: closed.append(True))
    owner = SimpleNamespace(
        _windows_volume=endpoint,
        _volume_sync_timer=SimpleNamespace(stop=lambda: None),
        _last_windows_volume=70,
        _last_windows_muted=False,
        _windows_engine_unity_set=True,
        db=SimpleNamespace(get_setting=lambda _key, default: "42", set_setting=lambda *_: None),
        engine=SimpleNamespace(set_volume=lambda _value: None),
        _set_volume_widgets=lambda *_args, **_kwargs: None,
    )

    main_window.KraiMainWindow._fallback_to_software_volume(owner)

    assert closed == [True]
    assert owner._windows_volume is None


def test_closed_windows_master_volume_does_not_uninitialize_twice(monkeypatch):
    com = FakeComtypes()
    monkeypatch.setattr(main_window.platform, "system", lambda: "Windows")
    monkeypatch.setattr(main_window, "comtypes", com)
    monkeypatch.setattr(
        main_window, "AudioUtilities",
        SimpleNamespace(GetSpeakers=lambda: FakeDevice()),
    )
    volume = main_window.WindowsMasterVolume()
    volume.close()

    assert volume._com_initialized is False
    assert volume._closed is True
    assert com.calls.count("uninitialize") == 1
