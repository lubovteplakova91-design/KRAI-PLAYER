from types import SimpleNamespace

from krai_player.core.engine import KraiPlaybackEngine


class FakeVideoPlayer:
    def __init__(self):
        self.calls = []

    def is_playing(self):
        return True

    def pause(self):
        self.calls.append(("pause",))

    def next_frame(self):
        self.calls.append(("next_frame",))
        return 0

    def video_take_snapshot(self, number, filepath, width, height):
        self.calls.append(("snapshot", number, filepath, width, height))
        return 0

    def video_set_aspect_ratio(self, aspect):
        self.calls.append(("aspect", aspect))
        return 0

    def video_set_scale(self, scale):
        self.calls.append(("scale", scale))
        return 0

    def video_set_adjust_int(self, option, value):
        self.calls.append(("adjust_enable", option, value))
        return 0

    def video_set_adjust_float(self, option, value):
        self.calls.append(("adjust", option, value))
        return 0

    def audio_set_volume(self, value):
        pass

    def stop(self):
        pass

    def release(self):
        pass


def make_engine(monkeypatch):
    monkeypatch.setattr(KraiPlaybackEngine, "_init_vlc", lambda self: None)
    engine = KraiPlaybackEngine()
    engine.poll_timer.stop()
    engine.player = FakeVideoPlayer()
    engine.vlc = SimpleNamespace(
        VideoAdjustOption=SimpleNamespace(
            Enable=0, Brightness=1, Contrast=2, Saturation=3
        )
    )
    return engine


def test_frame_step_snapshot_and_aspect_ratio_delegate_to_libvlc(monkeypatch, tmp_path):
    engine = make_engine(monkeypatch)
    snapshot = tmp_path / "frame.png"

    assert engine.video_next_frame()
    assert engine.video_take_snapshot(str(snapshot))
    assert engine.set_video_aspect_ratio("16:9")
    assert engine.set_video_aspect_ratio(None)

    assert ("pause",) in engine.player.calls
    assert ("next_frame",) in engine.player.calls
    assert ("snapshot", 0, str(snapshot), 0, 0) in engine.player.calls
    assert ("aspect", "16:9") in engine.player.calls
    assert ("aspect", None) in engine.player.calls
    engine.release()


def test_video_zoom_is_clamped_and_adjustments_are_enabled(monkeypatch):
    engine = make_engine(monkeypatch)

    assert engine.set_video_scale(5.0)
    assert ("scale", 2.0) in engine.player.calls
    assert engine.set_video_adjustment("brightness", 1.2)
    assert ("adjust_enable", 0, 1) in engine.player.calls
    assert ("adjust", 1, 1.2) in engine.player.calls
    assert not engine.set_video_adjustment("unsupported", 1.0)
    engine.release()
