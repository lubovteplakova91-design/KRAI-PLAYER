from types import SimpleNamespace

import pytest

from krai_player.core.engine import KraiPlaybackEngine


class _FakeMedia:
    def __init__(self):
        self.options = []

    def add_option(self, option):
        self.options.append(option)


class _FakeVlcInstance:
    def __init__(self):
        self.locations = []
        self.media_objects = []

    def media_new_location(self, url):
        self.locations.append(url)
        media = _FakeMedia()
        self.media_objects.append(media)
        return media

    def media_new(self, path):
        raise AssertionError(f"Network URL was treated as a local path: {path}")


class _FakePlayer:
    def __init__(self):
        self.media = None

    def audio_set_volume(self, _volume):
        return 0

    def set_media(self, media):
        self.media = media

    def play(self):
        return 0


@pytest.mark.parametrize(
    "url",
    [
        "rtsp://media.example/live",
        "rtsps://media.example/live",
        "rtmp://media.example/live",
        "udp://239.1.1.1:1234",
        "srt://media.example:9000",
    ],
)
def test_load_and_play_uses_vlc_remote_location_for_supported_iptv_protocols(monkeypatch, url):
    monkeypatch.setattr(KraiPlaybackEngine, "_init_vlc", lambda self: None)
    monkeypatch.setattr(
        "krai_player.core.engine.QTimer.singleShot",
        lambda *_args, **_kwargs: None,
    )
    engine = KraiPlaybackEngine()
    engine.poll_timer.stop()
    engine.instance = _FakeVlcInstance()
    engine.player = _FakePlayer()
    engine.vlc = SimpleNamespace(State=SimpleNamespace(Playing="playing"))
    engine.video_widget_id = None
    engine._apply_equalizer = lambda: None
    engine._set_audio_spectrum_active = lambda _active: None

    engine.load_and_play(
        url,
        {"provider": "IPTV", "media_type": "video", "title": "Authorized stream"},
    )

    assert engine.instance.locations == [url]
    assert engine.current_path == url
    assert engine.player.media is engine.instance.media_objects[0]
    assert ":network-caching=1500" in engine.player.media.options
    assert ":http-reconnect" not in engine.player.media.options
    engine.poll_timer.stop()
