from types import SimpleNamespace

from krai_player.ui import main_window


class FakeLabel:
    def __init__(self):
        self.text = ""

    def setText(self, value):
        self.text = str(value)


class FakeCheckbox:
    def __init__(self, checked=True):
        self.checked = checked

    def isChecked(self):
        return self.checked


def _owner(*, rights=True, status="Временно недоступен"):
    return SimpleNamespace(
        iptv_auto_reconnect_checkbox=FakeCheckbox(True),
        iptv_current_channel={
            "url": "http://127.0.0.1:1234/stream.avi",
            "name": "Local test",
            "rights_confirmed_by_user": rights,
            "availability_status": status,
        },
        iptv_reconnect_attempt=0,
        iptv_reconnect_generation=0,
        iptv_status_lbl=FakeLabel(),
        _retry_iptv_channel=lambda generation: None,
        _play_iptv_channel=lambda channel, _retry=False: None,
    )


def test_transient_iptv_error_schedules_retry_and_stale_generation_is_ignored(monkeypatch):
    scheduled = []
    monkeypatch.setattr(
        main_window.QTimer,
        "singleShot",
        lambda milliseconds, callback: scheduled.append((milliseconds, callback)),
    )
    owner = _owner()
    retried = []
    owner._play_iptv_channel = lambda channel, _retry=False: retried.append((channel, _retry))

    main_window.KraiMainWindow._schedule_iptv_reconnect(owner)

    assert owner.iptv_reconnect_attempt == 1
    assert owner.iptv_reconnect_generation == 1
    assert scheduled[0][0] == 2000
    assert "через 2 сек" in owner.iptv_status_lbl.text

    owner.iptv_reconnect_generation += 1
    scheduled[0][1]()
    assert retried == []


def test_iptv_retry_replays_current_channel_when_generation_matches():
    owner = _owner()
    owner.iptv_reconnect_generation = 7
    retried = []
    owner._play_iptv_channel = lambda channel, _retry=False: retried.append((channel, _retry))

    main_window.KraiMainWindow._retry_iptv_channel(owner, 7)

    assert retried == [(owner.iptv_current_channel, True)]


def test_iptv_reconnect_requires_rights_and_skips_auth_permission_and_format_errors(monkeypatch):
    scheduled = []
    monkeypatch.setattr(
        main_window.QTimer,
        "singleShot",
        lambda milliseconds, callback: scheduled.append((milliseconds, callback)),
    )

    owners = (
        _owner(rights=False),
        _owner(status="Требует авторизации"),
        _owner(status="Доступ запрещён · проверьте права/регион"),
        _owner(status="Ошибка формата"),
    )
    for owner in owners:
        main_window.KraiMainWindow._schedule_iptv_reconnect(owner)
        assert owner.iptv_reconnect_attempt == 0
        assert owner.iptv_reconnect_generation == 0

    assert scheduled == []


def test_iptv_reconnect_uses_two_five_ten_second_backoff_and_stops(monkeypatch):
    scheduled = []
    monkeypatch.setattr(
        main_window.QTimer,
        "singleShot",
        lambda milliseconds, callback: scheduled.append((milliseconds, callback)),
    )
    owner = _owner()

    for expected_ms in (2000, 5000, 10000):
        main_window.KraiMainWindow._schedule_iptv_reconnect(owner)
        assert scheduled[-1][0] == expected_ms

    main_window.KraiMainWindow._schedule_iptv_reconnect(owner)
    assert len(scheduled) == 3
    assert owner.iptv_reconnect_attempt == 3
    assert "попытки исчерпаны" in owner.iptv_status_lbl.text
