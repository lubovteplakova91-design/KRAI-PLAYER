from krai_player.core.engine import KraiPlaybackEngine


class FakeMutePlayer:
    def __init__(self, mute_state=0, fail_set=False, fail_get=False):
        self.mute_state = mute_state
        self.fail_set = fail_set
        self.fail_get = fail_get
        self.set_calls = []

    def audio_set_mute(self, muted):
        if self.fail_set:
            raise RuntimeError("native mute failure")
        self.mute_state = int(bool(muted))
        self.set_calls.append(bool(muted))

    def audio_get_mute(self):
        if self.fail_get:
            raise RuntimeError("native mute read failure")
        return self.mute_state


def make_engine(monkeypatch):
    monkeypatch.setattr(KraiPlaybackEngine, "_init_vlc", lambda self: None)
    engine = KraiPlaybackEngine()
    engine.poll_timer.stop()
    return engine


def test_mute_state_is_retained_without_player_and_applied_to_later_player(monkeypatch):
    engine = make_engine(monkeypatch)
    assert engine.set_mute(True) is False
    assert engine.is_muted() is True

    player = FakeMutePlayer()
    engine.player = player
    assert engine.is_muted() is False
    assert engine.set_mute(True) is True
    assert player.set_calls == [True]
    assert engine.is_muted() is True


def test_mute_readback_unavailable_uses_last_successful_requested_state(monkeypatch):
    engine = make_engine(monkeypatch)
    player = FakeMutePlayer(mute_state=-1)
    engine.player = player

    assert engine.set_mute(True) is True
    player.mute_state = -1
    assert engine.is_muted() is True


def test_mute_native_errors_are_reported_and_do_not_fake_success(monkeypatch):
    engine = make_engine(monkeypatch)
    player = FakeMutePlayer(fail_set=True)
    engine.player = player
    errors = []
    engine.error_occurred.connect(errors.append)

    assert engine.set_mute(True) is False
    assert engine.is_muted() is False
    assert len(errors) == 1
    assert "mute" in errors[0].lower()


def test_mute_read_errors_are_reported_and_keep_last_known_state(monkeypatch):
    engine = make_engine(monkeypatch)
    player = FakeMutePlayer()
    engine.player = player
    assert engine.set_mute(True) is True
    player.fail_get = True
    errors = []
    engine.error_occurred.connect(errors.append)

    assert engine.is_muted() is True
    assert len(errors) == 1
