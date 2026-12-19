from krai_player.core.iptv import (
    RUSSIAN_FEDERAL_CHANNEL_IDS,
    enrich_channel_metadata,
    stream_url_identity,
)


def test_russian_federal_category_is_added_only_to_existing_exact_m3u_ids():
    imported = [
        {"name": "First Channel", "url": "https://example.test/first", "tvg_id": "ChannelOne.ru@HD", "group": "Без категории"},
        {"name": "Unlisted Channel", "url": "https://example.test/unlisted", "tvg_id": "ChannelOneExtra.ru", "group": "Без категории"},
    ]
    metadata = {
        "ChannelOne.ru": {"categories": ["general"], "country": "RU"},
        "ChannelOneExtra.ru": {"categories": ["general"], "country": "RU"},
    }

    result = enrich_channel_metadata(imported, metadata)

    assert "ChannelOne.ru" in RUSSIAN_FEDERAL_CHANNEL_IDS
    assert "Россия — федеральные" in result[0]["categories"]
    assert "Россия — федеральные" not in result[1]["categories"]
    assert result[0]["url"] == imported[0]["url"]
    assert result[1]["url"] == imported[1]["url"]


def test_category_metadata_maps_to_readable_russian_navigation_groups():
    imported = [
        {"name": "News", "url": "https://example.test/news", "tvg_id": "news.ru", "group": "Без категории"},
        {"name": "Sports", "url": "https://example.test/sports", "tvg_id": "sports.ru", "group": "Без категории"},
        {"name": "Kids", "url": "https://example.test/kids", "tvg_id": "kids.ru", "group": "Без категории"},
        {"name": "Business", "url": "https://example.test/business", "tvg_id": "business.ru", "group": "Без категории"},
    ]
    metadata = {
        "news.ru": {"categories": ["news"], "country": "RU"},
        "sports.ru": {"categories": ["sports"], "country": "RU"},
        "kids.ru": {"categories": ["kids"], "country": "RU"},
        "business.ru": {"categories": ["business"], "country": "RU"},
    }

    result = enrich_channel_metadata(imported, metadata)

    assert [item["group"] for item in result] == [
        "Новости", "Спортивные", "Детские", "Общественно-политические"
    ]


def test_other_country_channels_get_a_distinct_region_category():
    imported = [
        {"name": "International News", "url": "https://example.test/int", "tvg_id": "international.news", "group": "Новости"},
    ]
    metadata = {
        "international.news": {"categories": ["news"], "country": "US"},
    }

    result = enrich_channel_metadata(imported, metadata)

    assert result[0]["country"] == "US"
    assert "Другие страны" in result[0]["categories"]
    assert result[0]["group"] == "Новости"


def test_stream_url_identity_preserves_case_sensitive_path_and_query():
    lower = "HTTPS://STREAM.EXAMPLE/live/first?token=AbC"
    upper = "https://stream.example/live/First?token=abc"

    assert stream_url_identity(lower) != stream_url_identity(upper)
    assert stream_url_identity("HTTPS://STREAM.EXAMPLE/live/first") == (
        "https://stream.example/live/first"
    )
