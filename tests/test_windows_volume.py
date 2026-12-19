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
        self.muted = False

    def set_volume(self, value):
        self.volumes.append(value)

    def is_muted(self):
        return self.muted

    def set_mute(self, value):
        self.muted = bool(value)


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
    owner._set_volume_widgets = lambda value, **_kwargs: setattr(owner, "displayed_volume", value)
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


class FakeVolumeEndpoint:
    def __init__(self, value=41, fail_set=False):
        self.value = value
        self.fail_set = fail_set

    def refresh_endpoint(self):
        return self

    def get_muted(self):
        return False

    def set_muted(self, muted):
        return bool(muted)

    def set_percent(self, value):
        if self.fail_set:
            raise OSError("endpoint disconnected")
        self.value = value

    def get_percent(self):
        return self.value


class ActiveTimer(FakeTimer):
    def isActive(self):
        return True


def test_volume_change_persists_actual_windows_endpoint_level():
    owner = make_owner("15")
    owner._windows_volume = FakeVolumeEndpoint(value=44)
    owner._volume_sync_timer = ActiveTimer()

    KraiMainWindow.on_volume_changed(owner, 62)

    assert owner._windows_volume.value == 62
    assert owner.engine.volumes == [100]
    assert owner.displayed_volume == 62
    assert owner.db.writes[-1] == ("volume", "62")


def test_volume_change_endpoint_failure_falls_back_and_persists_software_level():
    owner = make_owner("15")
    owner._windows_volume = FakeVolumeEndpoint(fail_set=True)
    owner._volume_sync_timer = ActiveTimer()

    KraiMainWindow.on_volume_changed(owner, 26)

    assert owner._windows_volume is None
    assert owner._volume_sync_timer.stopped
    assert owner.engine.volumes == [26]
    assert owner.displayed_volume == 26
    assert owner.db.writes[-1] == ("volume", "26")
