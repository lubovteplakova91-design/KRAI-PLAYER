"""Persistent Radio Browser favorites/history tests."""
from krai_player.core.radio_library import RadioLibrary


class FakeDatabase:
    def __init__(self):
        self.values = {}

    def get_setting(self, key, default=""):
        return self.values.get(key, default)

    def set_setting(self, key, value):
        self.values[key] = str(value)


def station(station_uuid="00000000-0000-4000-8000-000000000001", title="Test FM"):
    return {
        "provider": "Radio Browser",
        "station_uuid": station_uuid,
        "track_id": station_uuid,
        "title": title,
        "country": "Norway",
        "stream_url": "https://stream.example/radio",
        "source_url": "https://radio.example",
        "tags": "jazz",
    }


def test_favorites_toggle_and_remove_persist_across_library_instances():
    db = FakeDatabase()
    first = RadioLibrary(db)
    assert first.toggle_favorite(station()) is True
    assert first.is_favorite(station()["station_uuid"])
    second = RadioLibrary(db)
    assert second.favorites()[0]["title"] == "Test FM"
    assert second.toggle_favorite(station()) is False
    assert second.favorites() == []
    assert second.remove_favorite(station()["station_uuid"]) is False


def test_history_moves_replayed_station_to_front_without_duplicates():
    db = FakeDatabase()
    library = RadioLibrary(db, max_history=5)
    library.record_playback(station(title="First"))
    second = station("00000000-0000-4000-8000-000000000002", "Second")
    library.record_playback(second)
    library.record_playback(station(title="First again"))
    assert [item["station_uuid"] for item in library.history()] == [
        "00000000-0000-4000-8000-000000000001",
        "00000000-0000-4000-8000-000000000002",
    ]
    assert library.history()[0]["title"] == "First again"


def test_history_is_bounded_and_corrupt_settings_fail_closed():
    db = FakeDatabase()
    library = RadioLibrary(db, max_history=2)
    for index in range(1, 4):
        library.record_playback(station(
            f"00000000-0000-4000-8000-{index:012d}", f"Station {index}"
        ))
    assert len(library.history()) == 2
    db.set_setting(RadioLibrary.FAVORITES_KEY, "{not-json")
    assert library.favorites() == []


def test_library_rejects_non_http_streams_and_missing_identity():
    library = RadioLibrary(FakeDatabase())
    for item in (
        {"station_uuid": "station-x", "stream_url": "javascript:alert(1)"},
        {"stream_url": "https://stream.example"},
    ):
        try:
            library.toggle_favorite(item)
        except ValueError:
            pass
        else:
            raise AssertionError("unsafe or incomplete station must be rejected")



def test_history_clear_persists_and_is_idempotent():
    db = FakeDatabase()
    library = RadioLibrary(db)
    library.record_playback(station(title="First"))
    library.record_playback(station(
        "00000000-0000-4000-8000-000000000002", "Second"
    ))

    assert library.clear_history() == 2
    assert library.history() == []
    restored = RadioLibrary(db)
    assert restored.history() == []
    assert restored.clear_history() == 0
