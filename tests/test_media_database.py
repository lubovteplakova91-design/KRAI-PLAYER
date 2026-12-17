"""SQLite persistence, de-duplication and library sorting acceptance tests."""
from krai_player.core.database import MediaDatabase


def media(path, title, artist, duration, added):
    return {
        "file_path": str(path),
        "media_type": "audio",
        "title": title,
        "artist": artist,
        "album": "Test album",
        "duration_ms": duration,
        "resolution": "",
        "codec": "MP3",
        "bitrate": 320,
        "file_size": 1024,
        "modified_at_ns": 1,
        "poster_path": "",
        "added_at": added,
    }


def test_media_upsert_does_not_create_duplicate_library_rows(tmp_path):
    db = MediaDatabase(str(tmp_path / "library.sqlite3"))
    try:
        path = tmp_path / "duplicate.mp3"
        item = media(path, "First title", "Artist", 10000, 10)
        first_id = db.upsert_media(item)
        second = dict(item, title="Updated title")
        second_id = db.upsert_media(second)

        assert first_id == second_id
        assert db.count_media("audio") == 1
        assert db.get_media_by_path(str(path))["title"] == "Updated title"
    finally:
        db.conn.close()


def test_saved_playlist_and_track_order_survive_database_reopen(tmp_path):
    db_path = str(tmp_path / "library.sqlite3")
    db = MediaDatabase(db_path)
    first_id = db.upsert_media(media(tmp_path / "one.mp3", "One", "Artist", 10000, 1))
    second_id = db.upsert_media(media(tmp_path / "two.mp3", "Two", "Artist", 20000, 2))
    playlist_id = db.create_playlist("Persistent list")
    db.add_to_playlist(playlist_id, second_id)
    db.add_to_playlist(playlist_id, first_id)
    db.add_to_playlist(playlist_id, second_id)  # UNIQUE(playlist_id, media_id)
    db.conn.close()

    reopened = MediaDatabase(db_path)
    try:
        playlists = reopened.get_playlists()
        assert len(playlists) == 1
        assert playlists[0]["name"] == "Persistent list"
        assert playlists[0]["track_count"] == 2
        assert [item["title"] for item in reopened.get_playlist_items(playlist_id)] == [
            "Two", "One"
        ]
    finally:
        reopened.conn.close()


def test_library_sort_modes_cover_date_artist_title_and_duration(tmp_path):
    db = MediaDatabase(str(tmp_path / "library.sqlite3"))
    try:
        first_id = db.upsert_media(media(tmp_path / "first.mp3", "Zulu", "Beta", 30000, 10))
        second_id = db.upsert_media(media(tmp_path / "second.mp3", "Alpha", "Zulu", 10000, 30))
        third_id = db.upsert_media(media(tmp_path / "third.mp3", "Middle", "Alpha", 20000, 20))
        # Set deterministic added timestamps; upsert's production contract keeps
        # insertion time, while this test fixes the order to make comparisons exact.
        for media_id, added_at in ((first_id, 10), (second_id, 30), (third_id, 20)):
            db.conn.execute("UPDATE media_items SET added_at = ? WHERE id = ?", (added_at, media_id))
        db.conn.commit()

        assert [x["title"] for x in db.get_all_media("audio", sort_by="added_at_desc")] == [
            "Alpha", "Middle", "Zulu"
        ]
        assert [x["title"] for x in db.get_all_media("audio", sort_by="added_at_asc")] == [
            "Zulu", "Middle", "Alpha"
        ]
        assert [x["title"] for x in db.get_all_media("audio", sort_by="artist_asc")] == [
            "Middle", "Zulu", "Alpha"
        ]
        assert [x["title"] for x in db.get_all_media("audio", sort_by="title_asc")] == [
            "Alpha", "Middle", "Zulu"
        ]
        assert [x["title"] for x in db.get_all_media("audio", sort_by="duration_desc")] == [
            "Zulu", "Middle", "Alpha"
        ]
    finally:
        db.conn.close()
