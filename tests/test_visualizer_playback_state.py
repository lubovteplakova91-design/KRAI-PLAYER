from types import SimpleNamespace

import pytest

from krai_player.ui.main_window import KraiMainWindow


class VisualizerSpy:
    def __init__(self):
        self.playback_active = []

    def set_playback_active(self, active):
        self.playback_active.append(active)


class ButtonSpy:
    def __init__(self):
        self.icons = []

    def set_icon_name(self, name):
        self.icons.append(name)


@pytest.mark.parametrize(
    ("media_type", "state", "expected_active"),
    [
        ("audio", "playing", True),
        ("video", "playing", False),
        ("audio", "paused", False),
        ("video", "paused", False),
        (None, "playing", False),
    ],
)
def test_visualizer_animation_is_active_only_for_playing_audio(
    media_type, state, expected_active
):
    visualizer = VisualizerSpy()
    play_button = ButtonSpy()
    owner = SimpleNamespace(
        engine=SimpleNamespace(
            current_media_info={"media_type": media_type} if media_type else {}
        ),
        visualizer=visualizer,
        play_pause_btn=play_button,
        _sync_video_list_current_item=lambda: None,
        _sync_music_list_current_track=lambda: None,
        _sync_online_list_current_track=lambda: None,
        save_current_progress=lambda: None,
    )

    KraiMainWindow.on_engine_state_changed(owner, state)

    assert visualizer.playback_active == [expected_active]
    assert play_button.icons == ["pause" if state == "playing" else "play"]
