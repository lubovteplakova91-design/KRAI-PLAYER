from types import SimpleNamespace

from krai_player.core.constants import DEFAULT_VOLUME
from krai_player.ui.main_window import KraiMainWindow


class FakeTimer:
    def __init__(self):
        self.stopped = False

    def stop(self):
        self.stopped = True


class FakeEngine:
    def __init__(self):
        self.volumes = []

    def set_volume(self, value):
        self.volumes.append(value)


class FakeDatabase:
    def __init__(self, value):
        self.value = value
        self.writes = []

    def get_setting(self, key, default=""):
        return self.value if key == "volume" else default

    def set_setting(self, key, value):
        self.writes.append((key, value))


def make_owner(saved_volume="37"):
    owner = SimpleNamespace(
        _windows_volume=object(),
        _volume_sync_timer=FakeTimer(),
        _last_windows_volume=82,
        db=FakeDatabase(saved_volume),
        engine=FakeEngine(),
    )
    owner._set_volume_widgets = lambda value: setattr(owner, "displayed_volume", value)
    return owner


def test_windows_volume_failure_falls_back_to_persisted_safe_level():
    owner = make_owner("37")

    value = KraiMainWindow._fallback_to_software_volume(owner)

    assert value == 37
    assert owner._windows_volume is None
    assert owner._volume_sync_timer.stopped
    assert owner.displayed_volume == 37
    assert owner.engine.volumes == [37]
    assert owner.db.writes == [("volume", "37")]
    assert owner._last_windows_volume is None


def test_invalid_saved_volume_uses_conservative_default():
    owner = make_owner("not-a-number")

    value = KraiMainWindow._fallback_to_software_volume(owner)

    assert value == DEFAULT_VOLUME
    assert owner.engine.volumes == [DEFAULT_VOLUME]


def test_windows_volume_poll_error_disables_endpoint_and_does_not_force_100_percent():
    owner = make_owner("29")
    class BrokenEndpoint:
        def get_percent(self):
            raise OSError("endpoint disconnected")

    owner._windows_volume = BrokenEndpoint()
    owner._fallback_to_software_volume = lambda: KraiMainWindow._fallback_to_software_volume(owner)

    KraiMainWindow._poll_windows_volume(owner)

    assert owner._windows_volume is None
    assert owner.engine.volumes == [29]
    assert owner.displayed_volume == 29
