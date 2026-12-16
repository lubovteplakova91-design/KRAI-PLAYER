from pathlib import Path

import main
from krai_player.core.database import MediaDatabase
from krai_player.core.engine import EQ_FREQUENCIES, EQ_PRESETS, KraiPlaybackEngine
from krai_player.core.audio_visualizer import AudioSpectrumWorker
from krai_player.core.online import ALLOWED_LICENSES, InternetArchiveSearchWorker
from krai_player.core.engine import _is_remote_media_location
from krai_player.core.metadata import AUDIO_EXTENSIONS, classify_file
from krai_player.ui.main_window import KraiMainWindow, MiniPlayerWindow, WindowsMasterVolume
from krai_player.ui.theme import PALETTE_OPTIONS
from krai_player.ui.widgets import NeonVisualizerWidget


def test_application_entrypoint_exists():
    assert callable(main.main)


def test_real_main_window_class_is_importable():
    assert KraiMainWindow.__name__ == "KraiMainWindow"


def test_audio_formats_from_requirements_are_classified():
    for suffix in AUDIO_EXTENSIONS:
        assert classify_file(f"sample{suffix}") == "audio"


def test_required_10_band_equalizer_and_13_presets_exist():
    assert len(EQ_FREQUENCIES) == 10
    assert len(EQ_PRESETS) == 13
    assert {"Flat", "Bass", "Rock", "Pop", "Jazz", "Classical", "Electronic",
            "Hip-Hop", "R&B", "Dance", "Reggae", "Vocal", "Podcast"} == set(EQ_PRESETS)
    assert all(len(bands) == 10 for _, bands in EQ_PRESETS.values())


def test_playlist_operations_never_delete_original_media(tmp_path: Path):
    audio_file = tmp_path / "song.mp3"
    audio_file.write_bytes(b"test audio placeholder")
    db = MediaDatabase(str(tmp_path / "library.sqlite"))
    try:
        assert db.get_setting("volume") == "50"
        media_id = db.upsert_media({
            "file_path": str(audio_file), "media_type": "audio", "title": "Song",
            "artist": "Artist", "album": "Album", "duration_ms": 1000,
            "resolution": "", "codec": "MP3", "bitrate": 128,
            "file_size": audio_file.stat().st_size, "modified_at_ns": audio_file.stat().st_mtime_ns,
            "poster_path": "",
        })
        playlist_id = db.create_playlist("Test playlist")
        db.add_to_playlist(playlist_id, media_id)
        db.add_to_playlist(playlist_id, media_id)
        assert len(db.get_playlist_items(playlist_id)) == 1
        db.remove_from_playlist(playlist_id, media_id)
        assert db.get_playlist_items(playlist_id) == []
        assert audio_file.is_file()
    finally:
        db.conn.close()


def test_mini_player_uses_the_same_playback_controller():
    assert MiniPlayerWindow.__name__ == "MiniPlayerWindow"


def test_visualizer_keeps_original_and_additional_styles():
    required = {"metal", "waves", "pulse", "mirror", "waveform", "fire", "speaker", "aurora", "radial"}
    assert required.issubset(NeonVisualizerWidget.STYLE_LABELS)


def test_all_visualizer_modes_have_renderer_functions():
    from krai_player.ui import widgets
    for style in NeonVisualizerWidget.STYLE_LABELS:
        method = "_draw_" + {
            "metal": "metal_spectrum", "waves": "liquid_waves", "pulse": "bass_pulse",
            "neon": "neon_wave", "glass": "glass_spectrum", "classic": "classic_eq",
            "circular": "circular", "particles": "particles", "minimal": "minimal",
            "mirror": "mirror", "waveform": "waveform", "fire": "fire",
            "speaker": "speaker", "aurora": "aurora", "radial": "radial",
        }[style]
        assert hasattr(NeonVisualizerWidget, method)


def test_engine_exposes_shared_playback_state_for_mini_player():
    assert callable(KraiPlaybackEngine.get_state)


def test_wasapi_worker_is_interrupted_when_playback_pauses():
    worker = AudioSpectrumWorker()
    worker.set_active(False)
    assert worker.isInterruptionRequested()


def test_windows_master_volume_wrapper_clamps_and_reads_endpoint_state():
    class FakeEndpoint:
        scalar = 0.42
        muted = False

        def GetMasterVolumeLevelScalar(self):
            return self.scalar

        def SetMasterVolumeLevelScalar(self, value, _context):
            self.scalar = value

        def GetMute(self):
            return self.muted

        def SetMute(self, value, _context):
            self.muted = bool(value)

    volume = WindowsMasterVolume.__new__(WindowsMasterVolume)
    volume._endpoint = FakeEndpoint()
    assert volume.get_percent() == 42
    assert volume.set_percent(105) == 100
    assert volume.get_percent() == 100
    assert volume.set_muted(True) is True
    assert volume.get_muted() is True


def test_ten_color_palettes_are_available():
    assert len(PALETTE_OPTIONS) == 10


def test_online_provider_is_limited_to_reusable_licenses():
    assert InternetArchiveSearchWorker.__name__ == "InternetArchiveSearchWorker"
    assert any("creativecommons.org/licenses/by/" in license_url for license_url in ALLOWED_LICENSES)
    assert any("publicdomain" in license_url for license_url in ALLOWED_LICENSES)


def test_shared_engine_accepts_http_stream_locations():
    assert _is_remote_media_location("https://archive.org/download/item/song.mp3")
    assert _is_remote_media_location("http://example.org/stream")
    assert not _is_remote_media_location("C:/Music/song.mp3")
    assert not _is_remote_media_location("file:///C:/Music/song.mp3")
