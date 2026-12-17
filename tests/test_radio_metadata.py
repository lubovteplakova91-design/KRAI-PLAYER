from types import SimpleNamespace

from krai_player.core import engine as engine_module
from krai_player.core.engine import KraiPlaybackEngine
from krai_player.ui.main_window import KraiMainWindow


class SignalCollector:
    def __init__(self):
        self.values = []

    def emit(self, value):
        self.values.append(dict(value))


class FakeMedia:
    def __init__(self, values):
        self.values = values

    def get_meta(self, key):
        return self.values.get(key)


def test_radio_metadata_poll_emits_icy_now_playing_and_artist(monkeypatch):
    values = {
        "now": "Test Artist - Test Song",
        "title": "Test Song",
        "artist": "Test Artist",
        "album": "Test Album",
        "genre": "Jazz",
    }
    media = FakeMedia(values)
    owner = SimpleNamespace(
        current_media_info={"provider": "Radio Browser"},
        player=SimpleNamespace(get_media=lambda: media),
        vlc=SimpleNamespace(Meta=SimpleNamespace(
            NowPlaying="now", Title="title", Artist="artist",
            Album="album", Genre="genre",
        )),
        _last_metadata_poll_at=0.0,
        _last_stream_metadata={},
        metadata_changed=SignalCollector(),
    )
    monkeypatch.setattr(engine_module.time, "monotonic", lambda: 10.0)

    KraiPlaybackEngine._poll_stream_metadata(owner)

    assert owner.metadata_changed.values == [{
        "now_playing": "Test Artist - Test Song",
        "title": "Test Song",
        "artist": "Test Artist",
        "album": "Test Album",
        "genre": "Jazz",
    }]


def test_radio_metadata_poll_is_throttled_and_suppresses_duplicates(monkeypatch):
    values = {"now": "Artist - Song"}
    media = FakeMedia(values)
    owner = SimpleNamespace(
        current_media_info={"provider": "Radio Browser"},
        player=SimpleNamespace(get_media=lambda: media),
        vlc=SimpleNamespace(Meta=SimpleNamespace(
            NowPlaying="now", Title="title", Artist="artist",
            Album="album", Genre="genre",
        )),
        _last_metadata_poll_at=0.0,
        _last_stream_metadata={},
        metadata_changed=SignalCollector(),
    )
    clock = [10.0]
    monkeypatch.setattr(engine_module.time, "monotonic", lambda: clock[0])

    KraiPlaybackEngine._poll_stream_metadata(owner)
    clock[0] = 10.5
    KraiPlaybackEngine._poll_stream_metadata(owner)
    clock[0] = 11.1
    KraiPlaybackEngine._poll_stream_metadata(owner)

    assert len(owner.metadata_changed.values) == 1
    values["now"] = "Artist - Another Song"
    clock[0] = 12.2
    KraiPlaybackEngine._poll_stream_metadata(owner)
    assert len(owner.metadata_changed.values) == 2


def test_radio_metadata_poll_ignores_non_radio_media(monkeypatch):
    calls = []
    owner = SimpleNamespace(
        current_media_info={"provider": "Audius"},
        player=SimpleNamespace(get_media=lambda: calls.append("media")),
        vlc=SimpleNamespace(Meta=SimpleNamespace(NowPlaying="now")),
        _last_metadata_poll_at=0.0,
        _last_stream_metadata={},
        metadata_changed=SignalCollector(),
    )
    monkeypatch.setattr(engine_module.time, "monotonic", lambda: 10.0)

    KraiPlaybackEngine._poll_stream_metadata(owner)

    assert calls == []
    assert owner.metadata_changed.values == []


def test_radio_metadata_ui_displays_current_song_and_album():
    label = SimpleNamespace(text="", setText=lambda value: setattr(label, "text", str(value)))
    owner = SimpleNamespace(
        engine=SimpleNamespace(current_media_info={"provider": "Radio Browser"}),
        current_radio_station={"title": "Jazz Radio"},
        radio_now_playing_lbl=label,
    )

    KraiMainWindow._on_engine_metadata_changed(
        owner,
        {"now_playing": "Artist - Song", "artist": "Artist", "title": "Song", "album": "Album"},
    )

    assert label.text == "Сейчас играет: Artist — Song · альбом: Album"


def test_radio_metadata_ui_parses_combined_now_playing_field():
    label = SimpleNamespace(text="", setText=lambda value: setattr(label, "text", str(value)))
    owner = SimpleNamespace(
        engine=SimpleNamespace(current_media_info={"provider": "Radio Browser"}),
        current_radio_station={"title": "Station"},
        radio_now_playing_lbl=label,
    )

    KraiMainWindow._on_engine_metadata_changed(
        owner, {"now_playing": "Artist - Song"}
    )

    assert label.text == "Сейчас играет: Artist — Song"



def test_radio_metadata_prefers_now_playing_when_title_is_station_name():
    label = SimpleNamespace(text="", setText=lambda value: setattr(label, "text", str(value)))
    owner = SimpleNamespace(
        engine=SimpleNamespace(current_media_info={"provider": "Radio Browser"}),
        current_radio_station={"title": "Jazz Radio"},
        radio_now_playing_lbl=label,
    )

    KraiMainWindow._on_engine_metadata_changed(
        owner,
        {"now_playing": "Actual Song", "title": "Jazz Radio"},
    )

    assert label.text == "Сейчас играет: Actual Song"
