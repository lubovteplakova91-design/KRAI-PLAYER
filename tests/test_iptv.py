from datetime import datetime, timezone
import json

import pytest

from krai_player.core.iptv import (
    IPTVChannel, IPTVError, IPTVLibrary, current_programme,
    parse_m3u, parse_xmltv,
)


def test_parse_m3u_preserves_tvg_fields_and_group():
    text = """#EXTM3U
#EXTINF:-1 tvg-id="one" tvg-name="News HD" tvg-logo="https://img.example/logo.png" group-title="Новости" tvg-country="RU",Первый канал
https://stream.example/live.m3u8
"""
    channels = parse_m3u(text, source="https://list.example/playlist.m3u")
    assert len(channels) == 1
    channel = channels[0]
    assert channel.name == "Первый канал"
    assert channel.tvg_id == "one"
    assert channel.logo == "https://img.example/logo.png"
    assert channel.group == "Новости"
    assert channel.country == "RU"
    assert channel.url == "https://stream.example/live.m3u8"


def test_parse_m3u_resolves_relative_streams_and_deduplicates():
    text = """#EXTM3U
#EXTINF:-1,Channel A
../a/index.m3u8
#EXTINF:-1,Channel A duplicate
https://host.example/a/index.m3u8
"""
    channels = parse_m3u(text, source="https://host.example/lists/main.m3u")
    assert len(channels) == 1
    assert channels[0].url == "https://host.example/a/index.m3u8"


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "smb://media.example/share/channel",
        "ftp://media.example/live",
        "javascript:alert(1)",
        "rtsp://user:password@media.example/live",
    ],
)
def test_parse_m3u_rejects_unsafe_or_credentialed_streams(url):
    assert parse_m3u(f"#EXTM3U\n#EXTINF:-1,Unsafe\n{url}\n") == []


def test_parse_m3u_requires_header_and_bounds_size():
    with pytest.raises(IPTVError):
        parse_m3u("https://example/live.m3u8")
    with pytest.raises(IPTVError):
        parse_m3u("#EXTM3U\n" + "x" * (5 * 1024 * 1024))


def test_xmltv_parses_utc_and_programmes():
    text = """<?xml version="1.0"?>
<tv>
 <channel id="channel.1"><display-name>Первый канал</display-name></channel>
 <programme channel="channel.1" start="20261217120000 +0300" stop="20261217130000 +0300">
  <title>Новости</title><desc>Выпуск новостей</desc><category>Новости</category>
 </programme>
</tv>"""
    channels, programmes = parse_xmltv(text)
    assert channels["channel.1"]["name"] == "Первый канал"
    assert programmes[0].start == datetime(2026, 12, 17, 9, 0, tzinfo=timezone.utc)
    assert programmes[0].stop == datetime(2026, 12, 17, 10, 0, tzinfo=timezone.utc)


def test_xmltv_rejects_dtd_and_invalid_root():
    with pytest.raises(IPTVError):
        parse_xmltv('<!DOCTYPE tv [<!ENTITY x "boom">]><tv/>')
    with pytest.raises(IPTVError):
        parse_xmltv("<playlist/>")


def test_current_programme_matches_active_slot():
    from krai_player.core.iptv import EPGProgramme
    item = EPGProgramme("id", "Now", datetime(2026, 12, 17, 12, tzinfo=timezone.utc),
                        datetime(2026, 12, 17, 13, tzinfo=timezone.utc))
    assert current_programme([item], "id", datetime(2026, 12, 17, 12, 30, tzinfo=timezone.utc)) == item
    assert current_programme([item], "id", datetime(2026, 12, 17, 13, tzinfo=timezone.utc)) is None


class FakeDB:
    def __init__(self):
        self.values = {}
    def get_setting(self, key, default=""):
        return self.values.get(key, default)
    def set_setting(self, key, value):
        self.values[key] = str(value)


def test_iptv_library_persists_favorites_and_bounded_history():
    db = FakeDB()
    library = IPTVLibrary(db, history_limit=2)
    channel = IPTVChannel("One", "https://one.example/live")
    assert library.replace_channels([channel]) == 1
    assert library.channels()[0]["name"] == "One"
    assert library.toggle_favorite(channel.url) is True
    assert library.toggle_favorite(channel.url) is False
    library.record_play({"name": "One", "url": channel.url})
    library.record_play({"name": "Two", "url": "https://two.example/live"})
    library.record_play({"name": "Three", "url": "https://three.example/live"})
    assert [x["name"] for x in library.history()] == ["Three", "Two"]


def test_russian_catalog_source_metadata_is_explicitly_inferred_from_url():
    text = """#EXTM3U
#EXTINF:-1 group-title="Новости",News
https://cdn.example/live.m3u8
"""
    channels = parse_m3u(
        text, source="https://iptv-org.github.io/iptv/countries/ru.m3u"
    )
    assert channels[0].country == "RU"

def test_iptv_library_manages_multiple_sources_without_overwriting_other_channels():
    db = FakeDB()
    library = IPTVLibrary(db)
    one = library.add_source("RU catalog", "https://lists.example/ru.m3u")
    two = library.add_source("Regional", "https://lists.example/region.m3u")
    library.replace_source_channels(one, [{"name": "One", "url": "https://one.example/live"}])
    library.replace_source_channels(two, [{"name": "Two", "url": "https://two.example/live"}])
    assert {x["name"] for x in library.channels()} == {"One", "Two"}
    assert library.remove_source(one["id"]) is True
    assert [x["name"] for x in library.channels()] == ["Two"]
    assert len(library.sources()) == 1


def test_geo_blocked_catalog_entries_are_excluded():
    text = """#EXTM3U
#EXTINF:-1 tvg-id="blocked.ru@SD",Channel (720p) [Geo-blocked]
https://stream.example/blocked.m3u8
#EXTINF:-1 tvg-id="open.ru@SD",Open Channel
https://stream.example/open.m3u8
"""
    channels = parse_m3u(text, source="https://iptv-org.github.io/iptv/countries/ru.m3u")
    assert [item.name for item in channels] == ["Open Channel"]


def test_channel_metadata_enriches_categories_without_claiming_stream_rights():
    from krai_player.core.iptv import parse_channel_metadata, enrich_channel_metadata
    csv_text = """id,name,owners,country,categories,is_nsfw,website
NewsRU.ru,News RU,Owner,RU,news;general,FALSE,https://news.example/
AdultRU.ru,Adult RU,Owner,RU,adult,TRUE,https://adult.example/
NewsUS.us,News US,Owner,US,news,FALSE,https://us.example/
"""
    metadata = parse_channel_metadata(csv_text, country="RU")
    assert "NewsRU.ru" in metadata
    assert "AdultRU.ru" not in metadata
    assert "NewsUS.us" not in metadata
    enriched = enrich_channel_metadata(
        [{"name": "News RU", "url": "https://stream.example/news", "tvg_id": "NewsRU.ru@HD", "group": "Без категории"}],
        metadata,
    )
    assert enriched[0]["group"] == "Новости"
    assert enriched[0]["categories"] == ["Новости", "Общие"]
    assert enriched[0]["availability_status"] == "Не проверен"


def test_local_playlist_source_is_persisted_and_can_be_removed(tmp_path):
    db = FakeDB()
    library = IPTVLibrary(db)
    playlist = tmp_path / "local.m3u"
    playlist.write_text("""#EXTM3U
""", encoding="utf-8")
    source = library.add_source("Local playlist", str(playlist), kind="local")
    assert source["kind"] == "local"
    assert library.remove_source(source["id"]) is True
    assert library.sources() == []


def test_source_content_update_resets_user_rights_attestation():
    db = FakeDB()
    library = IPTVLibrary(db)
    source = library.add_source("Authorized list", "https://lists.example/live.m3u")
    library.update_source(source["id"], rights_confirmed_by_user=True)
    library.replace_source_channels(source, [{"name": "Channel", "url": "https://stream.example/live"}])
    saved_source = library.sources()[0]
    saved_channel = library.channels()[0]
    assert saved_source["rights_confirmed_by_user"] is False
    assert saved_channel["rights_confirmed_by_user"] is False
    assert saved_channel["rights_status"] == "Права не подтверждены"


def test_fetch_text_decompresses_bounded_gzip_payload(monkeypatch):
    import gzip
    from krai_player.core import iptv

    payload = gzip.compress(b"<tv><channel id='x'/></tv>")

    class FakeResponse:
        headers = {"Content-Encoding": "gzip"}
        def __init__(self):
            self.offset = 0

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def geturl(self):
            return "https://guide.example/guide.xml.gz"

        def read(self, size=-1):
            if size < 0:
                size = len(payload) - self.offset
            chunk = payload[self.offset:self.offset + size]
            self.offset += len(chunk)
            return chunk

    monkeypatch.setattr(iptv, "urlopen", lambda *_args, **_kwargs: FakeResponse())
    assert iptv.fetch_text("https://guide.example/guide.xml.gz", max_bytes=1024) == "<tv><channel id='x'/></tv>"


def test_local_gzip_xmltv_file_loads_channel_and_programme(tmp_path):
    import gzip
    from krai_player.core.iptv import load_xmltv_file

    xml = """<?xml version="1.0"?>
<tv>
  <channel id="news.ru"><display-name>News RU</display-name></channel>
  <programme start="20261217120000 +0000" stop="20261217130000 +0000" channel="news.ru">
    <title>News at noon</title>
  </programme>
</tv>
"""
    path = tmp_path / "guide.xml.gz"
    path.write_bytes(gzip.compress(xml.encode("utf-8")))
    channels, programmes = load_xmltv_file(str(path))
    assert channels["news.ru"]["name"] == "News RU"
    assert programmes[0].title == "News at noon"



def test_iptv_user_data_survives_real_sqlite_close_and_reopen(tmp_path):
    from krai_player.core.database import MediaDatabase

    database_path = tmp_path / "krai-player.db"
    playlist_path = tmp_path / "owned-playlist.m3u"
    playlist_path.write_text("#EXTM3U\n", encoding="utf-8")
    stream_url = "https://authorized.example/live/news.m3u8"

    database = MediaDatabase(str(database_path))
    library = IPTVLibrary(database)
    source = library.add_source("Authorized local playlist", str(playlist_path), kind="local")
    channel = IPTVChannel(
        "Authorized News",
        stream_url,
        tvg_id="authorized.news",
        group="Новости",
        country="RU",
        source=str(playlist_path),
    )
    assert library.replace_source_channels(source, [channel]) == 1
    assert library.toggle_favorite(stream_url) is True
    library.record_play(channel.as_dict())
    library.update_source(source["id"], rights_confirmed_by_user=True)
    database.set_setting("iptv_epg_local_path", str(tmp_path / "guide.xml"))
    database.set_setting("iptv_network_caching_ms", "2500")
    database.conn.close()

    reopened_database = MediaDatabase(str(database_path))
    reopened_library = IPTVLibrary(reopened_database)
    try:
        assert reopened_library.sources()[0]["id"] == source["id"]
        assert reopened_library.sources()[0]["rights_confirmed_by_user"] is True
        assert reopened_library.channels()[0]["url"] == stream_url
        assert reopened_library.channels()[0]["name"] == "Authorized News"
        assert reopened_library.favorites() == [stream_url]
        assert reopened_library.history()[0]["url"] == stream_url
        assert reopened_database.get_setting("iptv_epg_local_path") == str(tmp_path / "guide.xml")
        assert reopened_database.get_setting("iptv_network_caching_ms") == "2500"
    finally:
        reopened_database.conn.close()



def test_xmltv_channel_matching_uses_exact_id_then_unique_display_name():
    from krai_player.core.iptv import match_xmltv_channel_id

    epg_channels = {
        "first.id": {"id": "first.id", "name": "Первый канал", "names": ["Первый канал", "Первый"]},
        "news.id": {"id": "news.id", "name": "Новости 24", "names": ["Новости 24"]},
    }
    assert match_xmltv_channel_id(
        {"name": "Different display name", "tvg_id": "first.id@HD"}, epg_channels
    ) == "first.id"
    assert match_xmltv_channel_id(
        {"name": "ПЕРВЫЙ   КАНАЛ", "tvg_id": ""}, epg_channels
    ) == "first.id"
    assert match_xmltv_channel_id(
        {"name": "Новости 24", "tvg_id": ""}, epg_channels
    ) == "news.id"


def test_xmltv_channel_matching_does_not_guess_ambiguous_names():
    from krai_player.core.iptv import match_xmltv_channel_id

    epg_channels = {
        "one": {"id": "one", "name": "Новости", "names": ["Новости"]},
        "two": {"id": "two", "name": "Новости", "names": ["Новости"]},
    }
    assert match_xmltv_channel_id({"name": "Новости"}, epg_channels) == ""
    assert match_xmltv_channel_id({"name": "Новости"}, {}) == ""



def test_identical_playlist_refresh_preserves_rights_and_live_verification():
    db = FakeDB()
    library = IPTVLibrary(db)
    source = library.add_source("Authorized list", "https://lists.example/live.m3u")
    channel = {
        "name": "Channel",
        "url": "https://stream.example/live",
        "tvg_id": "channel.example",
        "group": "Новости",
    }
    library.replace_source_channels(source, [channel])
    library.update_source(source["id"], rights_confirmed_by_user=True)
    saved = library.channels()[0]
    saved.update({
        "rights_confirmed_by_user": True,
        "rights_status": "Пользователь подтвердил права",
        "availability_status": "Видеокадр + аудиовыход + длительность подтверждены",
        "video_frame_confirmed": True,
        "audio_loopback_status": "detected",
        "playback_duration_confirmed": True,
        "playing_duration_seconds": 18.4,
    })
    library.replace_channels([saved])
    library.toggle_favorite(channel["url"])
    library.record_play(saved)

    refreshed = dict(channel)
    refreshed["name"] = "Channel Updated"
    assert library.replace_source_channels(source, [refreshed]) == 1

    saved_source = library.sources()[0]
    saved_channel = library.channels()[0]
    assert saved_source["rights_confirmed_by_user"] is True
    assert saved_channel["rights_confirmed_by_user"] is True
    assert saved_channel["rights_status"] == "Пользователь подтвердил права"
    assert saved_channel["name"] == "Channel Updated"
    assert saved_channel["video_frame_confirmed"] is True
    assert saved_channel["audio_loopback_status"] == "detected"
    assert saved_channel["playback_duration_confirmed"] is True
    assert saved_channel["playing_duration_seconds"] == 18.4
    assert library.favorites() == [channel["url"]]
    assert library.history()[0]["url"] == channel["url"]


def test_xmltv_matching_uses_alternative_tvg_ids_and_source_tvg_name():
    from krai_player.core.iptv import match_xmltv_channel_id

    epg_channels = {
        "provider.news": {
            "id": "provider.news",
            "name": "International News",
            "names": ["International News", "News HD"],
        }
    }
    by_alternative_id = IPTVChannel(
        "Локальное название", "https://stream.example/news",
        tvg_id="unknown.id|provider.news",
    )
    by_tvg_name = IPTVChannel(
        "Канал 7", "https://stream.example/news",
        tvg_id="not.present", tvg_name="News HD",
    )
    assert match_xmltv_channel_id(by_alternative_id, epg_channels) == "provider.news"
    assert match_xmltv_channel_id(by_tvg_name, epg_channels) == "provider.news"


def test_xmltv_matching_does_not_guess_ambiguous_tvg_name():
    from krai_player.core.iptv import match_xmltv_channel_id

    epg_channels = {
        "news.one": {"id": "news.one", "name": "News HD", "names": ["News HD"]},
        "news.two": {"id": "news.two", "name": "News HD", "names": ["News HD"]},
    }
    channel = IPTVChannel(
        "Другое название", "https://stream.example/news",
        tvg_id="missing", tvg_name="News HD",
    )
    assert match_xmltv_channel_id(channel, epg_channels) == ""
