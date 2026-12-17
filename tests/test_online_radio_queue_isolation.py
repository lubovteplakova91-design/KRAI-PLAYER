from types import SimpleNamespace

from krai_player.ui import main_window as mw
from krai_player.ui.main_window import KraiMainWindow


class FakeLabel:
    def __init__(self):
        self.text = ""

    def setText(self, value):
        self.text = str(value)


class FakeEngine:
    def __init__(self, info=None, state="Error"):
        self.current_media_info = dict(info or {})
        self.current_path = "https://stream.example/live"
        self.player = SimpleNamespace(get_state=lambda: state)
        self.vlc = SimpleNamespace(State=SimpleNamespace(
            Error="Error", Ended="Ended", Stopped="Stopped", Playing="Playing"
        ))
        self.loads = []

    def load_and_play(self, path, info, resume_ms=0):
        self.loads.append((path, dict(info), resume_ms))


def test_radio_play_does_not_replace_or_clear_music_queue():
    queue = [
        {"file_path": "C:/Music/one.mp3", "title": "One", "media_type": "audio"},
        {"file_path": "C:/Music/two.mp3", "title": "Two", "media_type": "audio"},
    ]
    suspended = {"file_path": "C:/Music/one.mp3", "position_ms": 12000}
    engine = FakeEngine({"media_type": "audio", "provider": "Local"})
    owner = SimpleNamespace(
        play_queue=queue,
        queue_index=1,
        engine=engine,
        switch_page=lambda key, restore_playback=True: None,
        current_radio_station=None,
        _radio_reconnect_attempt=3,
        _radio_reconnect_enabled=False,
        radio_status_lbl=FakeLabel(),
        _shutdown_requested=False,
    )
    station = {
        "station_uuid": "00000000-0000-4000-8000-000000000001",
        "title": "Jazz FM",
        "country": "Norway",
        "tags": "jazz",
        "stream_url": "https://radio.example/live",
        "source_url": "https://radio.example",
    }
    owner._tab_playback_state = {"music": suspended}
    owner._last_saved_pos = 12000

    KraiMainWindow._play_radio_station(owner, station)

    assert owner.play_queue is queue
    assert owner.queue_index == 1
    assert owner._tab_playback_state["music"] is suspended
    assert owner._radio_reconnect_attempt == 0
    assert owner._radio_reconnect_enabled is True
    assert engine.loads[0][0] == station["stream_url"]
    assert engine.loads[0][1]["provider"] == "Radio Browser"


def test_next_and_previous_do_not_cross_from_radio_into_music_queue():
    calls = []
    owner = SimpleNamespace(
        engine=SimpleNamespace(current_media_info={"provider": "Radio Browser", "media_type": "audio"}),
        play_queue=[{"file_path": "C:/Music/song.mp3"}],
        queue_index=0,
        _is_radio_playback=lambda: True,
        _find_queue_index_for_current_media=lambda: -1,
        play_media_item=lambda *args, **kwargs: calls.append(("local", args, kwargs)),
        play_online_track=lambda *args, **kwargs: calls.append(("online", args, kwargs)),
        shuffle_enabled=False,
    )

    KraiMainWindow.play_next(owner)
    KraiMainWindow.play_previous(owner)

    assert calls == []
    assert owner.queue_index == 0


def test_metadata_only_search_results_are_excluded_from_online_queue():
    playable = {
        "provider": "Audius", "track_id": "ok", "title": "Playable",
        "stream_url": "https://stream.example/track",
    }
    metadata_only = {
        "provider": "Last.fm", "track_id": "meta", "title": "Metadata",
        "stream_url": "",
    }
    captured = []
    owner = SimpleNamespace(
        _selected_online_track=lambda: playable,
        online_tracks=[playable, metadata_only],
        play_online_track=lambda track, queue=None: captured.append((track, queue)),
    )

    KraiMainWindow.play_selected_online_track(owner)

    assert captured[0][0] is playable
    assert captured[0][1] == [playable]


def test_queue_navigation_skips_metadata_only_online_rows():
    metadata = {"is_online": True, "provider": "Last.fm", "file_path": "", "stream_url": ""}
    current = {"file_path": "C:/Music/current.mp3", "title": "Current"}
    next_online = {
        "is_online": True, "provider": "Audius", "track_id": "next",
        "file_path": "https://stream.example/next", "stream_url": "https://stream.example/next",
    }
    calls = []
    owner = SimpleNamespace(
        engine=SimpleNamespace(current_media_info={"media_type": "audio"}, current_path=current["file_path"]),
        play_queue=[current, metadata, next_online],
        queue_index=0,
        shuffle_enabled=False,
        _is_radio_playback=lambda: False,
        _find_queue_index_for_current_media=lambda: 0,
        play_online_track=lambda item, queue=None: calls.append(("online", item)),
        play_media_item=lambda item, queue=None, prompt_resume=False: calls.append(("local", item)),
    )

    KraiMainWindow.play_next(owner)

    assert calls == [("online", next_online)]
    assert owner.queue_index == 2


def test_radio_reconnect_uses_backoff_and_current_station_only(monkeypatch):
    scheduled = []
    monkeypatch.setattr(mw.QTimer, "singleShot", lambda delay, callback: scheduled.append((delay, callback)))
    info = {
        "provider": "Radio Browser",
        "station_uuid": "00000000-0000-4000-8000-000000000001",
        "stream_url": "https://radio.example/live",
    }
    engine = FakeEngine(info, state="Error")
    owner = SimpleNamespace(
        _shutdown_requested=False,
        _radio_reconnect_enabled=True,
        _radio_reconnect_attempt=0,
        _radio_reconnect_delays=(2, 4, 8),
        _radio_play_generation=7,
        current_radio_station=dict(info),
        engine=engine,
        radio_status_lbl=FakeLabel(),
        _is_radio_playback=lambda: True,
    )

    KraiMainWindow._schedule_radio_reconnect(owner, "network error")

    assert len(scheduled) == 1
    assert scheduled[0][0] == 2000
    assert "1/3" in owner.radio_status_lbl.text
    scheduled[0][1]()
    assert engine.loads == [("https://radio.example/live", info, 0)]


def test_radio_reconnect_callback_is_cancelled_after_manual_stop_or_new_media(monkeypatch):
    scheduled = []
    monkeypatch.setattr(mw.QTimer, "singleShot", lambda delay, callback: scheduled.append(callback))
    info = {
        "provider": "Radio Browser",
        "station_uuid": "00000000-0000-4000-8000-000000000001",
        "stream_url": "https://radio.example/live",
    }
    engine = FakeEngine(info, state="Error")
    owner = SimpleNamespace(
        _shutdown_requested=False,
        _radio_reconnect_enabled=True,
        _radio_reconnect_attempt=0,
        _radio_reconnect_delays=(2,),
        _radio_play_generation=3,
        current_radio_station=dict(info),
        engine=engine,
        radio_status_lbl=FakeLabel(),
        _is_radio_playback=lambda: True,
    )

    KraiMainWindow._schedule_radio_reconnect(owner, "network error")
    owner._radio_reconnect_enabled = False
    scheduled.pop()()
    assert engine.loads == []

    owner._radio_reconnect_enabled = True
    owner._radio_reconnect_attempt = 0
    KraiMainWindow._schedule_radio_reconnect(owner, "network error")
    owner._radio_play_generation += 1
    scheduled.pop()()
    assert engine.loads == []


def test_radio_end_schedules_reconnect_instead_of_advancing_music(monkeypatch):
    scheduled = []
    engine = SimpleNamespace(
        crossfade_active=False,
        current_path="https://radio.example/live",
        current_media_info={"provider": "Radio Browser", "media_type": "audio"},
    )
    owner = SimpleNamespace(
        engine=engine,
        _last_auto_advanced_path=None,
        _is_radio_playback=lambda: True,
        _schedule_radio_reconnect=lambda reason: scheduled.append(reason),
        repeat_mode="all",
        play_queue=[{"file_path": "C:/Music/song.mp3"}],
        queue_index=0,
    )

    KraiMainWindow._handle_track_finished(owner, engine.current_path)

    assert scheduled == ["поток завершился"]
    assert owner.queue_index == 0



def test_explicit_stop_cancels_radio_reconnect():
    stopped = []
    engine = SimpleNamespace(
        current_media_info={"provider": "Radio Browser", "media_type": "audio"},
        stop=lambda: stopped.append(True),
    )
    owner = SimpleNamespace(
        engine=engine,
        _is_radio_playback=lambda: True,
        _radio_reconnect_enabled=True,
        _radio_reconnect_pending=True,
        _radio_play_generation=4,
    )

    KraiMainWindow.handle_media_key(owner, "stop")

    assert stopped == [True]
    assert owner._radio_reconnect_enabled is False
    assert owner._radio_reconnect_pending is False
    assert owner._radio_play_generation == 5
