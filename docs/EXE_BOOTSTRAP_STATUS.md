# KRAI PLAYER — EXE bootstrap

This branch introduces a separately packaged minimal real desktop player. It does not claim that the full legacy feature set or fullscreen video lifecycle is complete.

Implemented in source: Qt desktop window, native video child widget, LibVLC media player, local audio/video file selection, playlist, play/pause, previous/next, seek, volume and F11 fullscreen toggle.

Build: Windows 2022 x64 GitHub Actions downloads VLC 3.0.21, packages DLLs and plugins with PyInstaller, compiles sources, performs an eight-second process-startup smoke test and uploads a portable ZIP.

Acceptance boundary: a passing smoke test proves only that the packaged GUI process stays alive for eight seconds. It does not prove audio output, decoded video frames, fullscreen stability, installer behavior or compatibility on the user's Windows 11 PC.
