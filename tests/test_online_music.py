from urllib.parse import unquote

import pytest

from krai_player.core import online_music as online


def test_license_allowlist_excludes_nc_nd_and_unknown_licenses():
    assert online._allowed_cc_license("https://creativecommons.org/licenses/by/4.0/")
    assert online._allowed_cc_license("http://creativecommons.org/licenses/by-sa/4.0/")
    assert online._allowed_cc_license("https://creativecommons.org/publicdomain/zero/1.0/")
    assert not online._allowed_cc_license("https://creativecommons.org/licenses/by-nc/4.0/")
    assert not online._allowed_cc_license("https://creativecommons.org/licenses/by-nd/4.0/")
    assert not online._allowed_cc_license("")


def test_jamendo_search_returns_only_allowed_streams(monkeypatch):
    provider = online.JamendoProvider(client_id="test-client")
    request_urls = []

    def fake_request(url, headers=None, data=None, timeout=12):
        request_urls.append(url)
        return {"results": [
            {
                "id": "1", "name": "Allowed", "artist_name": "Artist",
                "duration": 120, "license_ccurl": "https://creativecommons.org/licenses/by/4.0/",
                "audio": "https://cdn.example/allowed.mp3",
            },
            {
                "id": "2", "name": "NC", "artist_name": "Artist",
                "license_ccurl": "https://creativecommons.org/licenses/by-nc/4.0/",
                "audio": "https://cdn.example/nc.mp3",
            },
        ]}

    monkeypatch.setattr(online, "_json_request", fake_request)
    results = provider.search("test")
    assert len(results) == 1
    assert results[0].track_id == "1"
    assert results[0].duration_ms == 120_000
    assert results[0].as_dict()["is_online"] is True
    from urllib.parse import parse_qs, urlparse
    params = parse_qs(urlparse(request_urls[0]).query)
    assert params["type"] == ["single albumtrack"]
    assert params["include"] == ["licenses musicinfo"]
    assert params["ccnc"] == ["false"]
    assert params["ccnd"] == ["false"]


def test_jamendo_requires_registered_client_id():
    with pytest.raises(online.OnlineProviderError):
        online.JamendoProvider(client_id="").search("test")


def test_audius_search_filters_gated_and_unlicensed_tracks(monkeypatch):
    provider = online.AudiusProvider(api_key="test-key")
    seen_headers = []

    def fake_request(url, headers=None, data=None, timeout=12):
        seen_headers.append(dict(headers or {}))
        return {"data": [
            {
                "id": "a1", "title": "Allowed", "duration": 60,
                "license": "CC-BY-4.0", "is_streamable": True,
                "is_stream_gated": False, "is_available": True,
                "user": {"name": "Artist"}, "artwork": {},
                "permalink": "https://audius.co/artist/allowed",
            },
            {
                "id": "a2", "title": "Gated", "duration": 60,
                "license": "CC-BY", "is_streamable": True,
                "is_stream_gated": True, "is_available": True,
            },
            {
                "id": "a3", "title": "All rights reserved", "duration": 60,
                "license": "All Rights Reserved", "is_streamable": True,
                "is_stream_gated": False, "is_available": True,
            },
        ]}

    monkeypatch.setattr(online, "_json_request", fake_request)
    results = provider.search("test")
    assert [track.track_id for track in results] == ["a1", "a3"]
    assert results[0].license_url == "https://creativecommons.org/licenses/by/4.0/"
    assert results[0].stream_url.endswith("/tracks/a1/stream")
    assert results[1].license_url == "https://openaudiofoundation.org/open-music-license.pdf"
    assert "Audius Open Music License" in results[1].attribution
    assert results[1].stream_url.endswith("/tracks/a3/stream")
    assert seen_headers == [{"x-api-key": "test-key"}]


def test_soundcloud_uses_playable_access_and_cc_license(monkeypatch):
    provider = online.SoundCloudProvider(client_id="id", client_secret="secret", aggregation_approved=True)

    def fake_request(url, headers=None, data=None, timeout=12):
        if "oauth/token" in url:
            return {"access_token": "token", "expires_in": 3600}
        if "/tracks?" in url:
            return [{
                "id": 1, "urn": "soundcloud:tracks:1", "title": "Allowed",
                "duration": 90_000, "access": "playable", "streamable": True,
                "license": "cc-by", "user": {"username": "Artist"},
                "artwork_url": "", "permalink_url": "https://soundcloud.com/artist/allowed",
            }]
        if "/streams" in url:
            return {
                "hls_mp3_128_url": "https://api.soundcloud.com/tracks/soundcloud:tracks:1/streams/legacy-mp3/",
                "hls_aac_160_url": "https://api.soundcloud.com/tracks/soundcloud:tracks:1/streams/aac-160/",
                "hls_aac_96_url": "https://api.soundcloud.com/tracks/soundcloud:tracks:1/streams/aac-96/",
            }
        raise AssertionError(url)

    resolved = []

    def fake_resolve(url, headers=None, timeout=12):
        resolved.append((url, dict(headers or {})))
        return "https://stream.example/audio"

    monkeypatch.setattr(online, "_json_request", fake_request)
    monkeypatch.setattr(online, "_resolve_redirect_url", fake_resolve)
    results = provider.search("test")
    assert len(results) == 1
    assert results[0].track_id == "soundcloud:tracks:1"
    assert results[0].duration_ms == 90_000
    assert results[0].stream_url == "https://stream.example/audio"
    assert resolved == [(
        "https://api.soundcloud.com/tracks/soundcloud:tracks:1/streams/aac-160/",
        {"Authorization": "OAuth token", "Accept": "application/json; charset=utf-8"},
    )]


def test_soundcloud_requires_registered_application_credentials():
    with pytest.raises(online.OnlineProviderError):
        online.SoundCloudProvider(client_id="", client_secret="", aggregation_approved=True).search("test")


def test_internet_archive_search_uses_only_publicly_licensed_mp3(monkeypatch):
    provider = online.InternetArchiveProvider()
    search_urls = []

    def fake_request(url, headers=None, data=None, timeout=12):
        if "advancedsearch.php" in url:
            search_urls.append(url)
            return {"response": {"docs": [
                {"identifier": "licensed-item", "title": "Archive Song",
                 "creator": "Archive Artist", "licenseurl": "https://creativecommons.org/licenses/by/4.0/"}
            ]}}
        if "metadata/licensed-item" in url:
            return {
                "metadata": {
                    "title": "Archive Song", "creator": "Archive Artist",
                    "licenseurl": "https://creativecommons.org/licenses/by/4.0/",
                },
                "files": [
                    {"name": "cover.jpg", "format": "JPEG"},
                    {"name": "song.mp3", "format": "VBR MP3", "length": "42"},
                ],
            }
        raise AssertionError(url)

    monkeypatch.setattr(online, "_json_request", fake_request)
    results = provider.search("Archive Song")
    assert len(results) == 1
    assert results[0].duration_ms == 42_000
    assert results[0].stream_url.endswith("/song.mp3")
    assert results[0].source_url.endswith("/licensed-item")
    params = __import__("urllib.parse", fromlist=["parse_qs", "urlparse"])
    query = params.parse_qs(params.urlparse(search_urls[0]).query)
    assert "album" in query["q"][0]
    assert "album" in query["fl[]"]


def test_libvlc_engine_uses_remote_location_for_online_track(monkeypatch):
    from krai_player.core.engine import KraiPlaybackEngine

    class FakeMediaPlayer:
        def __init__(self):
            self.media = None

        def set_media(self, media):
            self.media = media

        def play(self):
            return 0

    class FakeInstance:
        def __init__(self):
            self.location = None

        def media_new_location(self, location):
            self.location = location
            return ("remote-media", location)

    monkeypatch.setattr(KraiPlaybackEngine, "_init_vlc", lambda self: None)
    engine = KraiPlaybackEngine()
    engine.poll_timer.stop()
    engine.instance = FakeInstance()
    engine.player = FakeMediaPlayer()
    monkeypatch.setattr(engine, "_start_audio_spectrum", lambda: None)
    monkeypatch.setattr(engine, "_apply_equalizer", lambda: None)
    monkeypatch.setattr(engine, "_autodetect_external_subtitle", lambda _path: None)

    stream_url = "https://stream.example/audio.mp3"
    engine.load_and_play(
        stream_url,
        {"media_type": "audio", "title": "Online track", "is_online": True},
    )

    assert engine.instance.location == stream_url
    assert engine.player.media == ("remote-media", stream_url)


def test_soundcloud_falls_back_to_aac_96_when_aac_160_is_unavailable(monkeypatch):
    provider = online.SoundCloudProvider(client_id="id", client_secret="secret", aggregation_approved=True)

    def fake_request(url, headers=None, data=None, timeout=12):
        if "oauth/token" in url:
            return {"access_token": "token", "expires_in": 3600}
        if "/tracks?" in url:
            return [{
                "id": 2, "urn": "soundcloud:tracks:2", "title": "AAC fallback",
                "duration": 45_000, "access": "playable", "streamable": True,
                "license": "cc-by", "user": {"username": "Artist"},
                "artwork_url": "", "permalink_url": "https://soundcloud.com/artist/fallback",
            }]
        if "/streams" in url:
            return {
                "hls_aac_96_url": "https://api.soundcloud.com/tracks/soundcloud:tracks:2/streams/aac-96/"
            }
        raise AssertionError(url)

    resolved = []

    def fake_resolve(url, headers=None, timeout=12):
        resolved.append(url)
        return "https://stream.example/aac-96.m3u8"

    monkeypatch.setattr(online, "_json_request", fake_request)
    monkeypatch.setattr(online, "_resolve_redirect_url", fake_resolve)
    results = provider.search("fallback")

    assert len(results) == 1
    assert results[0].stream_url == "https://stream.example/aac-96.m3u8"
    assert resolved == [
        "https://api.soundcloud.com/tracks/soundcloud:tracks:2/streams/aac-96/"
    ]


def test_soundcloud_api_is_disabled_without_separate_written_approval():
    provider = online.SoundCloudProvider(
        client_id="id", client_secret="secret", aggregation_approved=False
    )
    with pytest.raises(online.OnlineProviderError, match="written approval"):
        provider.search("test")


def test_online_queue_next_and_previous_select_online_tracks():
    from types import SimpleNamespace
    from krai_player.ui.main_window import KraiMainWindow

    first = {
        "is_online": True, "provider": "Audius", "track_id": "one",
        "stream_url": "https://stream.example/one",
        "file_path": "https://stream.example/one",
    }
    second = {
        "is_online": True, "provider": "Internet Archive", "track_id": "two",
        "stream_url": "https://stream.example/two",
        "file_path": "https://stream.example/two",
    }
    queue = [first, second]
    active_index = [0]
    played = []
    host = SimpleNamespace(
        play_queue=queue,
        queue_index=0,
        shuffle_enabled=False,
        engine=SimpleNamespace(current_media_info={"media_type": "audio"}),
        _find_queue_index_for_current_media=lambda: active_index[0],
        play_online_track=lambda item, queue=None: played.append((item, queue)),
        play_media_item=lambda *args, **kwargs: None,
    )

    KraiMainWindow.play_next(host)
    assert played == [(second, queue)]
    assert host.queue_index == 1

    active_index[0] = 1
    KraiMainWindow.play_previous(host)
    assert played[-1] == (first, queue)
    assert host.queue_index == 0


def test_online_result_label_distinguishes_unverified_stream_url():
    from krai_player.ui.main_window import _online_track_display_label

    label = _online_track_display_label({
        "title": "Example",
        "artist": "Artist",
        "provider": "Audius",
        "duration_ms": 120000,
        "stream_url": "https://stream.example/audio",
    })

    assert "Audius" in label
    assert "ссылка получена" in label
    assert "доступ не проверен" in label


def test_internet_archive_search_supports_partial_title_prefix(monkeypatch):
    provider = online.InternetArchiveProvider()
    request_urls = []

    def fake_request(url, headers=None, data=None, timeout=12):
        request_urls.append(url)
        return {"response": {"docs": []}}

    monkeypatch.setattr(online, "_json_request", fake_request)
    assert provider.search("Rhaps") == []
    from urllib.parse import parse_qs, urlparse
    query = parse_qs(urlparse(request_urls[0]).query)["q"][0]
    assert "title:Rhaps*" in query
    assert "creator:Rhaps*" in query
    assert "album:Rhaps*" in query


def test_lastfm_search_returns_metadata_without_fabricating_a_stream(monkeypatch):
    provider = online.LastFmProvider(api_key="test-key")
    seen = []

    def fake_request(url, headers=None, data=None, timeout=12):
        seen.append(url)
        return {"results": {"trackmatches": {"track": [{
            "name": "Песня", "artist": "Исполнитель", "mbid": "mbid-1",
            "duration": "183000", "url": "https://www.last.fm/music/artist/_/song",
            "image": [{"size": "large", "#text": "https://img.example/cover.jpg"}],
        }]}}}

    monkeypatch.setattr(online, "_json_request", fake_request)
    tracks = provider.search("Песня", limit=50)
    assert len(tracks) == 1
    assert tracks[0].title == "Песня"
    assert tracks[0].artist == "Исполнитель"
    assert tracks[0].duration_ms == 183000
    assert tracks[0].artwork_url == "https://img.example/cover.jpg"
    assert tracks[0].stream_url == ""
    assert tracks[0].as_dict()["playback_status"] == "metadata_only"
    assert "api_key=test-key" in seen[0]


def test_musicbrainz_search_returns_recording_metadata_without_audio(monkeypatch):
    provider = online.MusicBrainzProvider()
    seen = []

    def fake_request(url, headers=None, data=None, timeout=12):
        seen.append((url, headers))
        return {"recordings": [{
            "id": "recording-1", "title": "Ночная дорога", "length": 210000,
            "artist-credit": [{"name": "Группа", "artist": {"name": "Группа"}}],
            "releases": [{"id": "release-1", "title": "Альбом"}],
        }]}

    monkeypatch.setattr(online, "_musicbrainz_request", fake_request)
    tracks = provider.search("Ночная дорога", limit=50)
    assert len(tracks) == 1
    assert tracks[0].artist == "Группа"
    assert tracks[0].album == "Альбом"
    assert tracks[0].duration_ms == 210000
    assert tracks[0].stream_url == ""
    assert tracks[0].source_url.endswith("/recording/recording-1")
    assert "limit=50" in seen[0][0]


def test_apple_itunes_search_keeps_promotional_preview_out_of_stream_url(monkeypatch):
    provider = online.AppleItunesProvider(country="RU")

    def fake_request(url, headers=None, data=None, timeout=12):
        assert "country=RU" in url
        assert "limit=50" in url
        return {"resultCount": 1, "results": [{
            "trackId": 123, "trackName": "Русская песня", "artistName": "Артист",
            "collectionName": "Альбом", "trackTimeMillis": 201000,
            "artworkUrl100": "https://img.example/apple.jpg",
            "trackViewUrl": "https://music.apple.com/ru/album/123",
            "previewUrl": "https://audio.example/preview.m4a",
        }]}

    monkeypatch.setattr(online, "_json_request", fake_request)
    tracks = provider.search("Русская песня", limit=50)
    assert len(tracks) == 1
    assert tracks[0].title == "Русская песня"
    assert tracks[0].album == "Альбом"
    assert tracks[0].duration_ms == 201000
    assert tracks[0].artwork_url == "https://img.example/apple.jpg"
    assert tracks[0].preview_url == "https://audio.example/preview.m4a"
    assert tracks[0].stream_url == ""
    assert tracks[0].as_dict()["playback_status"] == "metadata_only"


def test_lastfm_requires_api_key():
    with pytest.raises(online.OnlineProviderError, match="LASTFM_API_KEY"):
        online.LastFmProvider(api_key="").search("test")


def test_cross_catalog_duplicates_prefer_playable_result_and_keep_sources():
    from krai_player.ui.main_window import _deduplicate_online_tracks

    records = [
        {
            "provider": "Last.fm", "track_id": "meta-1",
            "title": "Night Road", "artist": "The Group",
            "album": "Night Road EP", "stream_url": "",
            "source_url": "https://last.fm/track/1",
            "playback_status": "metadata_only",
        },
        {
            "provider": "Audius", "track_id": "stream-2",
            "title": "NIGHT ROAD", "artist": "The Group",
            "album": "Night Road EP", "stream_url": "https://cdn.example/track",
            "source_url": "https://audius.co/group/night-road",
            "playback_status": "stream_url_resolved",
        },
    ]

    merged = _deduplicate_online_tracks(records)

    assert len(merged) == 1
    assert merged[0]["provider"] == "Audius"
    assert merged[0]["stream_url"] == "https://cdn.example/track"
    assert merged[0]["alternate_sources"][0]["provider"] == "Last.fm"


def test_cross_catalog_dedup_does_not_merge_distinct_album_versions():
    from krai_player.ui.main_window import _deduplicate_online_tracks

    records = [
        {"provider": "A", "title": "Song", "artist": "Artist", "album": "Studio", "stream_url": ""},
        {"provider": "B", "title": "Song", "artist": "Artist", "album": "Live", "stream_url": ""},
    ]

    assert len(_deduplicate_online_tracks(records)) == 2


def test_lastfm_similar_tracks_are_real_metadata_only_recommendations(monkeypatch):
    provider = online.LastFmProvider(api_key="test-key")
    seen = []

    def fake_request(url, headers=None, data=None, timeout=12):
        seen.append(url)
        return {"similartracks": {"track": [{
            "name": "Похожая композиция", "artist": {"name": "Другой артист"},
            "match": "0.87", "url": "https://www.last.fm/music/other/_/similar",
        }]}}
    monkeypatch.setattr(online, "_json_request", fake_request)
    tracks = provider.similar_tracks("Seed Artist", "Seed Track", limit=12)
    assert len(tracks) == 1
    assert tracks[0].title == "Похожая композиция"
    assert tracks[0].artist == "Другой артист"
    assert tracks[0].stream_url == ""
    assert "track.getSimilar" in seen[0]
    assert "artist=Seed+Artist" in seen[0]


def test_lastfm_similar_artists_and_top_albums_are_metadata_only(monkeypatch):
    provider = online.LastFmProvider(api_key="test-key")
    methods = []

    def fake_call(method, **params):
        methods.append((method, params))
        if method == "artist.getSimilar":
            return {"similarartists": {"artist": [{
                "name": "Similar Artist", "match": "0.72",
                "url": "https://www.last.fm/music/Similar+Artist",
            }]}}
        if method == "artist.getTopAlbums":
            return {"topalbums": {"album": [{
                "name": "Album", "artist": {"name": "Seed Artist"},
                "url": "https://www.last.fm/music/Seed+Artist/Album",
            }]}}
        raise AssertionError(method)

    monkeypatch.setattr(provider, "_call_api", fake_call)
    artists = provider.similar_artists("Seed Artist", limit=5)
    albums = provider.top_albums("Seed Artist", limit=5)
    assert artists[0]["name"] == "Similar Artist"
    assert artists[0]["playback_status"] == "metadata_only"
    assert albums[0]["name"] == "Album"
    assert albums[0]["playback_status"] == "metadata_only"
    assert [entry[0] for entry in methods] == ["artist.getSimilar", "artist.getTopAlbums"]


def test_lastfm_genre_tag_recommendations_do_not_invent_streams(monkeypatch):
    provider = online.LastFmProvider(api_key="test-key")
    monkeypatch.setattr(provider, "_call_api", lambda method, **params: {
        "tracks": {"track": [{
            "name": "Tagged track", "artist": {"name": "Tagged artist"},
            "url": "https://www.last.fm/music/Tagged+artist/_/Tagged+track",
        }]}
    })
    tracks = provider.tag_top_tracks("dark ambient", limit=10)
    assert len(tracks) == 1
    assert tracks[0].stream_url == ""
    assert "Last.fm" in tracks[0].attribution



def test_ccmixter_search_is_metadata_only_when_direct_enclosure_is_blocked(monkeypatch):
    provider = online.CCMixterProvider()
    seen = []

    xml = """<?xml version="1.0"?>
    <rss version="2.0"
         xmlns:dc="http://purl.org/dc/elements/1.1/"
         xmlns:cc="http://creativecommons.org/ns#"
         xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd">
      <channel>
        <item>
          <title>Allowed Track</title>
          <link>https://ccmixter.org/files/artist/123</link>
          <guid>track-123</guid>
          <dc:creator>Test Artist</dc:creator>
          <cc:license>https://creativecommons.org/licenses/by/4.0/</cc:license>
          <itunes:duration>2:05</itunes:duration>
          <enclosure url="https://ccmixter.org/content/artist/123.mp3" type="audio/mpeg"/>
        </item>
        <item>
          <title>Non-commercial Track</title>
          <link>https://ccmixter.org/files/artist/456</link>
          <guid>track-456</guid>
          <dc:creator>Test Artist</dc:creator>
          <cc:license>https://creativecommons.org/licenses/by-nc/4.0/</cc:license>
          <enclosure url="https://ccmixter.org/content/artist/456.mp3" type="audio/mpeg"/>
        </item>
        <item>
          <title>Insecure Stream</title>
          <link>https://ccmixter.org/files/artist/789</link>
          <guid>track-789</guid>
          <dc:creator>Test Artist</dc:creator>
          <cc:license>https://creativecommons.org/licenses/by/4.0/</cc:license>
          <enclosure url="http://ccmixter.org/content/artist/789.mp3" type="audio/mpeg"/>
        </item>
      </channel>
    </rss>"""

    def fake_xml_request(url, timeout=12):
        seen.append(url)
        return online.ET.fromstring(xml)

    monkeypatch.setattr(online, "_xml_request", fake_xml_request)
    tracks = provider.search("ambient", limit=10)

    assert len(tracks) == 1
    assert tracks[0].track_id == "track-123"
    assert tracks[0].artist == "Test Artist"
    assert tracks[0].duration_ms == 125_000
    assert tracks[0].stream_url == ""
    assert tracks[0].as_dict()["playback_status"] == "metadata_only"
    assert tracks[0].license_url.endswith("/by/4.0/")
    assert "CC BY" in tracks[0].attribution
    from urllib.parse import parse_qs, urlparse
    params = parse_qs(urlparse(seen[0]).query)
    assert params["f"] == ["rss"]
    assert params["search"] == ["ambient"]
    assert params["lic"] == ["by"]


def test_ccmixter_rejects_missing_per_item_license(monkeypatch):
    provider = online.CCMixterProvider()
    xml = """<rss><channel><item>
      <title>No license</title>
      <link>https://ccmixter.org/files/artist/1</link>
      <guid>1</guid>
      <enclosure url="https://ccmixter.org/content/artist/1.mp3" type="audio/mpeg"/>
    </item></channel></rss>"""
    monkeypatch.setattr(
        online, "_xml_request", lambda *args, **kwargs: online.ET.fromstring(xml)
    )
    assert provider.search("test") == []


def test_ccmixter_is_registered_as_an_independent_provider():
    providers = online.create_online_providers({})
    assert "ccMixter" in providers
    assert isinstance(providers["ccMixter"], online.CCMixterProvider)



def test_audius_normalizes_relative_permalink_to_official_https_page(monkeypatch):
    provider = online.AudiusProvider()

    monkeypatch.setattr(online, "_json_request", lambda *args, **kwargs: {
        "data": [{
            "id": "relative-1", "title": "Relative", "duration": 30,
            "license": "CC-BY", "is_streamable": True,
            "is_stream_gated": False, "is_available": True,
            "user": {"name": "Artist"}, "permalink": "/artist/relative-track",
        }]
    })

    track = provider.search("relative")[0]
    assert track.source_url == "https://audius.co/artist/relative-track"


def test_internet_archive_limits_metadata_work_and_uses_bounded_parallel_requests(monkeypatch):
    provider = online.InternetArchiveProvider()
    calls = []

    docs = [
        {"identifier": f"licensed-{index}", "title": f"Song {index}",
         "creator": "Artist", "licenseurl": "https://creativecommons.org/licenses/by/4.0/"}
        for index in range(12)
    ]

    def fake_request(url, headers=None, data=None, timeout=12):
        calls.append((url, timeout))
        if "advancedsearch.php" in url:
            return {"response": {"docs": docs}}
        identifier = url.rsplit("/", 1)[-1]
        return {
            "metadata": {
                "title": identifier, "creator": "Artist",
                "licenseurl": "https://creativecommons.org/licenses/by/4.0/",
            },
            "files": [{"name": "song.mp3", "format": "MP3", "length": "10"}],
        }

    monkeypatch.setattr(online, "_json_request", fake_request)
    results = provider.search("song", limit=50)

    assert len(results) == 8
    search_call = next(call for call in calls if "advancedsearch.php" in call[0])
    metadata_calls = [call for call in calls if "/metadata/" in call[0]]
    from urllib.parse import parse_qs, urlparse
    assert parse_qs(urlparse(search_call[0]).query)["rows"] == ["24"]
    assert search_call[1] == 8
    assert len(metadata_calls) == 12
    assert {timeout for _, timeout in metadata_calls} == {5}



def test_wikimedia_commons_returns_only_https_audio_with_allowlisted_license(monkeypatch):
    provider = online.WikimediaCommonsProvider()
    seen = []

    def info(url, mime, license_url, page_id, title):
        return {
            "pageid": page_id,
            "title": f"File:{title}",
            "imageinfo": [{
                "url": url,
                "mime": mime,
                "mediatype": "AUDIO",
                "duration": 12.5,
                "extmetadata": {
                    "ObjectName": {"value": title},
                    "Artist": {"value": "<a href='/wiki/Artist'>Test Artist</a>"},
                    "LicenseUrl": {"value": license_url},
                    "Attribution": {"value": "Test Artist — " + title},
                    "NonFree": {"value": "false"},
                },
            }],
        }

    payload = {
        "query": {
            "pages": [
                info(
                    "https://upload.wikimedia.org/audio/free.ogg",
                    "audio/ogg",
                    "https://creativecommons.org/licenses/by/4.0/",
                    1,
                    "Free Song.ogg",
                ),
                info(
                    "https://upload.wikimedia.org/audio/nc.ogg",
                    "audio/ogg",
                    "https://creativecommons.org/licenses/by-nc/4.0/",
                    2,
                    "Non Commercial.ogg",
                ),
                info(
                    "https://upload.wikimedia.org/audio/not-audio.jpg",
                    "image/jpeg",
                    "https://creativecommons.org/licenses/by/4.0/",
                    3,
                    "Image.jpg",
                ),
                info(
                    "http://upload.wikimedia.org/audio/insecure.ogg",
                    "audio/ogg",
                    "https://creativecommons.org/licenses/by/4.0/",
                    4,
                    "Insecure.ogg",
                ),
            ]
        }
    }

    def fake_request(url, timeout=12, retries=0):
        seen.append((url, timeout, retries))
        return payload

    monkeypatch.setattr(online, "_json_request", fake_request)
    tracks = provider.search("ambient", limit=20)

    assert len(tracks) == 1
    track = tracks[0]
    assert track.provider == "Wikimedia Commons"
    assert track.title == "Free Song.ogg"
    assert track.artist == "Test Artist"
    assert track.duration_ms == 12_500
    assert track.stream_url.startswith("https://upload.wikimedia.org/")
    assert track.source_url.startswith("https://commons.wikimedia.org/wiki/File:")
    assert track.license_url.endswith("/by/4.0/")
    assert track.attribution == "Test Artist — Free Song.ogg"
    from urllib.parse import parse_qs, urlparse
    params = parse_qs(urlparse(seen[0][0]).query)
    assert params["gsrsearch"] == ["ambient filetype:audio"]
    assert params["gsrlimit"] == ["8"]
    assert seen[0][1:] == (8, 1)


def test_wikimedia_commons_is_registered_without_credentials():
    providers = online.create_online_providers({})
    assert isinstance(providers["Wikimedia Commons"], online.WikimediaCommonsProvider)


def test_json_request_retries_rate_limited_responses_once(monkeypatch):
    from urllib.error import HTTPError
    import io

    responses = [
        HTTPError("https://api.example/test", 503, "busy", {"Retry-After": "0"}, io.BytesIO(b"")),
        io.BytesIO(b'{"ok": true}'),
    ]
    calls = []

    def fake_urlopen(request, timeout=12):
        calls.append((request.full_url, timeout))
        response = responses.pop(0)
        if isinstance(response, HTTPError):
            raise response
        return response

    monkeypatch.setattr(online, "urlopen", fake_urlopen)
    monkeypatch.setattr(online.time, "sleep", lambda _seconds: None)

    assert online._json_request("https://api.example/test", timeout=4, retries=1) == {"ok": True}
    assert len(calls) == 2


def test_json_request_does_not_retry_rate_limit_when_server_backoff_is_long(monkeypatch):
    from urllib.error import HTTPError
    import io

    calls = []

    def fake_urlopen(request, timeout=12):
        calls.append(request.full_url)
        raise HTTPError(
            request.full_url, 429, "slow down", {"Retry-After": "60"},
            io.BytesIO(b""),
        )

    monkeypatch.setattr(online, "urlopen", fake_urlopen)
    with pytest.raises(online.OnlineProviderError, match="retry after 60s"):
        online._json_request("https://api.example/test", retries=1)
    assert len(calls) == 1



def test_musicbrainz_request_uses_timeout_and_retry_after_policy(monkeypatch):
    calls = []

    def fake_request(url, headers=None, timeout=12, retries=0):
        calls.append((url, headers, timeout, retries))
        return {"ok": True}

    monkeypatch.setattr(online, "_json_request", fake_request)
    monkeypatch.setattr(online, "_musicbrainz_last_request", 0.0)
    monkeypatch.setattr(online.time, "monotonic", lambda: 10.0)
    monkeypatch.setattr(online.time, "sleep", lambda _seconds: None)

    assert online._musicbrainz_request("https://musicbrainz.org/ws/2/recording/") == {"ok": True}
    assert calls == [(
        "https://musicbrainz.org/ws/2/recording/",
        {"Accept": "application/json"},
        8,
        1,
    )]


def test_audius_search_passes_native_genre_mood_and_offset(monkeypatch):
    provider = online.AudiusProvider()
    captured = {}

    def fake_request(url, headers=None, data=None, timeout=12):
        captured["url"] = url
        return {"data": []}

    monkeypatch.setattr(online, "_json_request", fake_request)
    assert provider.search(
        "", limit=25,
        filters={"genre": "Rock", "mood": "Грустная музыка"},
        offset=50,
    ) == []

    from urllib.parse import parse_qs, urlparse
    params = parse_qs(urlparse(captured["url"]).query)
    assert params["genre"] == ["Rock"]
    assert params["mood"] == ["Melancholy"]
    assert params["offset"] == ["50"]
    assert params["limit"] == ["25"]


def test_audius_rejects_genres_without_a_native_api_mapping(monkeypatch):
    provider = online.AudiusProvider()
    calls = []
    monkeypatch.setattr(
        online, "_json_request", lambda *args, **kwargs: calls.append(args) or {"data": []}
    )
    with pytest.raises(online.OnlineProviderError, match="не поддерживает жанровую категорию"):
        provider.search("", filters={"genre": "Неизвестный жанр"})
    assert calls == []


def test_jamendo_search_passes_native_genre_mood_and_offset(monkeypatch):
    provider = online.JamendoProvider(client_id="test-client")
    captured = {}

    def fake_request(url, headers=None, data=None, timeout=12):
        captured["url"] = url
        return {"results": []}

    monkeypatch.setattr(online, "_json_request", fake_request)
    assert provider.search(
        "", limit=25,
        filters={"genre": "Rock", "mood": "Спокойная"},
        offset=50,
    ) == []

    from urllib.parse import parse_qs, urlparse
    params = parse_qs(urlparse(captured["url"]).query)
    assert params["tags"] == ["rock"]
    assert params["fuzzytags"] == ["calm"]
    assert params["offset"] == ["50"]
    assert params["limit"] == ["25"]
    assert params["audioformat"] == ["mp32"]
