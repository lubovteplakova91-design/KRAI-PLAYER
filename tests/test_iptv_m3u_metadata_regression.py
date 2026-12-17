from krai_player.core.iptv import parse_m3u


def test_comma_inside_attribute_does_not_split_title():
    channels = parse_m3u(
        '#EXTM3U\n#EXTINF:-1 tvg-name="News, Local" group-title="News, Local",Actual title\n'
        'https://example.org/live/News.m3u8\n'
    )
    assert len(channels) == 1
    assert channels[0].name == "Actual title"
    assert channels[0].group == "News, Local"


def test_distinct_case_sensitive_paths_are_not_deduplicated():
    channels = parse_m3u(
        '#EXTM3U\n#EXTINF:-1,First\nhttps://example.org/Live.m3u8\n'
        '#EXTINF:-1,Second\nhttps://example.org/live.m3u8\n'
        '#EXTINF:-1,Duplicate\nhttps://example.org/Live.m3u8\n'
    )
    assert [c.name for c in channels] == ["First", "Second"]
