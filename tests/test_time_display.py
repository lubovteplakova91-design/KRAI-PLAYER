from krai_player.ui.widgets import format_track_position


def test_elapsed_and_remaining_time_formatting():
    assert format_track_position(30_000, 90_000, False) == "00:30"
    assert format_track_position(30_000, 90_000, True) == "−01:00"


def test_remaining_time_clamps_at_zero_and_handles_unknown_duration():
    assert format_track_position(120_000, 90_000, True) == "−00:00"
    assert format_track_position(12_000, 0, True) == "00:12"
    assert format_track_position(12_000, 0, False) == "00:12"


def test_remaining_time_mode_falls_back_to_elapsed_when_duration_unknown():
    from krai_player.ui.widgets import format_track_position

    assert format_track_position(12_000, 0, show_remaining=True) == "00:12"
    assert format_track_position(12_000, 0, show_remaining=False) == "00:12"



def test_elapsed_and_remaining_time_are_clamped_to_media_duration():
    assert format_track_position(120_000, 90_000, False) == "01:30"
    assert format_track_position(120_000, 90_000, True) == "−00:00"
