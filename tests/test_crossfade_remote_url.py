import ntpath
from types import SimpleNamespace

import krai_player.core.engine as engine_module
from krai_player.core.engine import KraiPlaybackEngine, _normalize_media_path


class FakeTimer:
    def __init__(self):
        self.started = False

    def start(self):
        self.started = True


class FakeIncomingPlayer:
    def __init__(self):
        self.media = None
        self.played = False
        self.mute_calls = []
        self.volume_calls = []

    def video_set_mouse_input(self, _enabled):
        pass

    def video_set_key_input(self, _enabled):
        pass

    def set_media(self, media):
        self.media = media

    def audio_set_mute(self, muted):
        self.mute_calls.append(bool(muted))
        return 0

    def audio_set_volume(self, value):
        self.volume_calls.append(int(value))
        return 0

    def play(self):
        self.played = True
        return 0


class FakeInstance:
    def __init__(self, incoming):
        self.incoming = incoming
        self.remote_urls = []

    def media_player_new(self):
        return self.incoming

    def media_new_location(self, url):
        self.remote_urls.append(url)
        return ("remote", url)


class FakeOutgoingPlayer:
    def get_state(self):
        return "Playing"


def _engine_for_crossfade(url_player):
    engine = KraiPlaybackEngine.__new__(KraiPlaybackEngine)
    engine._crossfade_player = None
    engine.player = FakeOutgoingPlayer()
    engine.instance = url_player
    engine.vlc = SimpleNamespace(State=SimpleNamespace(Playing="Playing"))
    engine.current_media_info = {"media_type": "audio", "title": "Current"}
    engine._last_state = "playing"
    engine.equalizer = None
    engine._volume = 50
    engine.is_muted = lambda: False
    engine._crossfade_timer = FakeTimer()
    return engine


def test_remote_url_normalization_preserves_http_url_on_windows(monkeypatch):
    # Exercise Windows path semantics even when the suite runs elsewhere.
    monkeypatch.setattr(engine_module.os, "path", ntpath)
    url = "https://cdn.example.test/audio/track.mp3?token=a%2Fb"

    assert _normalize_media_path(url) == url
    assert _normalize_media_path(r"C:\Music\Live\..\track.mp3") == r"C:\Music\track.mp3"


def test_crossfade_stores_exact_remote_url_for_handoff():
    url = "https://cdn.example.test/audio/track.mp3?token=a%2Fb"
    incoming = FakeIncomingPlayer()
    instance = FakeInstance(incoming)
    engine = _engine_for_crossfade(instance)

    started = KraiPlaybackEngine.crossfade_to(
        engine,
        url,
        {
            "file_path": url,
            "title": "Online track",
            "media_type": "audio",
            "is_online": True,
        },
        duration_ms=2500,
    )

    assert started is True
    assert instance.remote_urls == [url]
    assert incoming.media == ("remote", url)
    assert incoming.played is True
    assert engine._crossfade_target_path == url
    assert engine._crossfade_target_info["file_path"] == url
    assert engine._crossfade_timer.started is True



def test_all_supported_vlc_stream_urls_are_remote_media_not_local_files():
    from krai_player.core.engine import _is_remote_media_url

    urls = [
        "http://media.example/live",
        "https://media.example/live",
        "rtsp://media.example/live",
        "rtsps://media.example/live",
        "rtmp://media.example/live",
        "rtmps://media.example/live",
        "rtp://239.1.1.1:5004",
        "udp://239.1.1.1:1234",
        "mms://media.example/live",
        "mmsh://media.example/live",
        "mmsu://media.example/live",
        "srt://media.example:9000",
    ]
    assert all(_is_remote_media_url(url) for url in urls)
    assert not _is_remote_media_url("C:/Music/track.mp3")
    assert not _is_remote_media_url("file:///C:/Music/track.mp3")
