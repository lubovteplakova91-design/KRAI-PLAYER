from pathlib import Path

from krai_player.core import engine


def test_setup_vlc_environment_keeps_windows_dll_directory_handle_alive(tmp_path, monkeypatch):
    repository = tmp_path / "KRAI"
    core_dir = repository / "krai_player" / "core"
    core_dir.mkdir(parents=True)
    vlc_dir = repository / "vlc_runtime"
    vlc_dir.mkdir()
    (vlc_dir / "libvlc.dll").write_bytes(b"placeholder for path registration")

    class DllDirectoryHandle:
        pass

    handle = DllDirectoryHandle()
    registered = []

    monkeypatch.setattr(engine, "__file__", str(core_dir / "engine.py"))
    monkeypatch.delattr(engine.sys, "frozen", raising=False)
    monkeypatch.setattr(engine, "_VLC_DLL_DIRECTORY_HANDLES", {})
    monkeypatch.setattr(
        engine.os, "add_dll_directory",
        lambda path: registered.append(path) or handle,
        raising=False,
    )
    for key in ("PATH", "PYTHON_VLC_MODULE_PATH", "PYTHON_VLC_LIB_PATH", "VLC_PLUGIN_PATH"):
        monkeypatch.setenv(key, engine.os.environ.get(key, ""))

    expected = str(vlc_dir.resolve())
    assert engine.setup_vlc_environment() == str(vlc_dir)
    assert engine._VLC_DLL_DIRECTORY_HANDLES[expected] is handle
    assert registered == [expected]
    assert engine.os.environ["PYTHON_VLC_LIB_PATH"] == str(vlc_dir / "libvlc.dll")

    # Repeated engine construction must reuse the retained handle.
    assert engine.setup_vlc_environment() == str(vlc_dir)
    assert engine._VLC_DLL_DIRECTORY_HANDLES[expected] is handle
    assert registered == [expected]
