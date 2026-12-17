from tools.iptv_live_audit import select_test_channels


def test_select_test_channels_spreads_sample_across_categories_and_https_only():
    channels = [
        {"name": "News", "url": "https://a.example/live", "categories": ["Новости"]},
        {"name": "Movies", "url": "https://b.example/live", "categories": ["Кино"]},
        {"name": "Sports", "url": "https://c.example/live", "categories": ["Спорт"]},
        {"name": "Music", "url": "https://d.example/live", "categories": ["Музыка"]},
        {"name": "Kids", "url": "https://e.example/live", "categories": ["Детские"]},
        {"name": "Insecure", "url": "http://f.example/live", "categories": ["Новости"]},
        {"name": "Duplicate", "url": "https://a.example/live", "categories": ["Развлекательные"]},
    ]
    selected, categories = select_test_channels(channels, limit=5)
    assert len(selected) == 5
    assert len({item["url"] for item in selected}) == 5
    assert all(item["url"].startswith("https://") for item in selected)
    assert len({category for item in selected for category in item["categories"]}) >= 5
    assert len(categories) == 5


def test_select_test_channels_respects_limit_and_skips_empty_urls():
    channels = [
        {"name": "A", "url": "https://a.example/live", "group": "Новости"},
        {"name": "B", "url": "https://b.example/live", "group": "Кино"},
        {"name": "Empty", "url": "", "group": "Спорт"},
    ]
    selected, categories = select_test_channels(channels, limit=1)
    assert len(selected) == 1
    assert selected[0]["name"] == "B"
    assert categories == ["Кино", "Новости"]



def test_sustained_playback_gate_rejects_transient_playing_state():
    from tools.iptv_live_audit import _sustained_playback_confirmed

    assert not _sustained_playback_confirmed(0.9)
    assert not _sustained_playback_confirmed(4.99)
    assert _sustained_playback_confirmed(5.0)
    assert _sustained_playback_confirmed(6.5)
    assert not _sustained_playback_confirmed(6.5, requested_seconds=7)
    assert not _sustained_playback_confirmed("not-a-duration")



def test_select_test_channels_counts_unique_channel_ids_not_stream_variants():
    channels = [
        {
            "name": "Channel HD",
            "url": "https://a.example/1080.m3u8",
            "tvg_id": "channel.example@HD",
            "categories": ["Новости"],
        },
        {
            "name": "Channel SD",
            "url": "https://a.example/576.m3u8",
            "tvg_id": "channel.example@SD",
            "categories": ["Новости"],
        },
        {
            "name": "Other channel",
            "url": "https://b.example/live.m3u8",
            "tvg_id": "other.example",
            "categories": ["Кино"],
        },
    ]
    selected, categories = select_test_channels(channels, limit=20)
    assert {item["name"] for item in selected} == {"Channel HD", "Other channel"}
    assert len({item["tvg_id"].split("@", 1)[0] for item in selected}) == 2


def test_select_test_channels_deduplicates_names_with_quality_suffix_when_id_missing():
    channels = [
        {"name": "Первый канал (1080p)", "url": "https://a.example/1080.m3u8"},
        {"name": "Первый канал (720p)", "url": "https://a.example/720.m3u8"},
    ]
    selected, _categories = select_test_channels(channels, limit=20)
    assert len(selected) == 1
