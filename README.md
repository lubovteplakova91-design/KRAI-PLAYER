# KRAI PLAYER

A Windows-first desktop media player project built with Python, PySide6 and LibVLC.

## Current status

The first repository slice provides a runnable Qt application shell, media-file selection,
basic play/pause/stop controls, an initial native video surface, smoke tests and a Windows
x64 GitHub Actions build workflow.

**Important:** this is an early development foundation, not a finished player. The VLC
runtime must be installed separately for playback at this stage. Fullscreen video lifecycle,
frame-delivery diagnostics, audio library, equalizer, visualizer, online sources, RTSS
integration and the installer are not implemented or verified yet.

## Development

- Python 3.11 x64
- PySide6
- python-vlc (requires a matching 64-bit VLC runtime)

Install dependencies:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python main.py
```

Run tests:

```powershell
pytest -q
```

## Video validation policy

A successful package build is not proof of working video output. Fullscreen behavior must
be validated on Windows with real media frames and repeated window lifecycle transitions.
