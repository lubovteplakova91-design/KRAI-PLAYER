from krai_player.core.music_taxonomy import (
    GENRE_TREE, MOOD_TAGS, add_custom_genre, genre_names, genre_tags,
)
from krai_player.ui.discovery_worker import DiscoveryWorker


def test_genre_taxonomy_contains_requested_core_directions_and_subgenres():
    for genre in (
        "Русский шансон", "Дворовая песня", "Авторская песня", "Русский рэп",
        "Hip-Hop", "Trap", "Dark Rap", "Pop", "Rock", "Alternative",
        "Electronic", "Deep House", "Techno", "Trance", "Drum and Bass",
        "Ambient", "Jazz", "Blues", "Metal", "Folk", "Classical", "Reggae",
        "R&B", "Soul", "Indie", "Lo-Fi", "Instrumental", "Soundtracks",
    ):
        assert genre in GENRE_TREE
        assert genre_tags(genre)


def test_custom_genres_are_extensible_and_case_insensitive():
    custom = add_custom_genre([], "My local genre")
    assert custom == ["My local genre"]
    assert add_custom_genre(custom, "my local genre") == custom
    assert "My local genre" in genre_names(custom)


def test_mood_tags_are_explicit_provider_search_tags():
    assert MOOD_TAGS["Грустная музыка"] == "sad"
    assert MOOD_TAGS["Музыка для дороги"] == "road trip"


def test_discovery_worker_calls_official_similarity_method_and_returns_metadata():
    class Track:
        def as_dict(self):
            return {"provider": "Last.fm", "title": "Similar", "stream_url": ""}

    class Provider:
        def similar_tracks(self, artist, track, limit):
            assert (artist, track, limit) == ("Artist", "Seed", 30)
            return [Track()]

    worker = DiscoveryWorker(Provider(), "similar_tracks", {"artist": "Artist", "track": "Seed"})
    emitted = []
    worker.results_ready.connect(lambda items, error, mode: emitted.append((items, error, mode)))
    worker.run()
    assert emitted == [([{"provider": "Last.fm", "title": "Similar", "stream_url": ""}], "", "similar_tracks")]
