# KRAI PLAYER — implementation status

Working branch: `repair-audio-core` (the original `KRAI-PLAYER` branch is not modified).

## Implemented in source on this branch

- Restored the package layout required by `main.py`: `krai_player/core` and `krai_player/ui`.
- Added regression tests for application imports, database playlist safety, audio extension classification, EQ preset coverage, Windows volume wrapper behavior, visualizer renderers, and the compact player.
- Added all 13 named EQ presets and a persisted 10-band preamp control.
- Added editable/persisted N/P, Ctrl+M, Ctrl+O shortcuts and Windows WM_APPCOMMAND Play/Pause, Next, Previous, Stop handling.
- Changed keyboard volume increments to 2%; changed the fallback startup volume default to 50%.
- Added Windows endpoint mute read/write and polling so system mute is reflected by the player.
- Added elapsed/remaining time toggle, persisted between launches and available in the compact player.
- Replaced the button-only mini mode with a separate compact controller connected to the same playback engine.
- Added Mirror, Waveform, Fire, Speaker, Aurora and Radial visualizer renderers while retaining the existing renderer modes.
- Stopped the WASAPI loopback worker on pause/stop/video and restart it on audio resume.
- Extended audio file recognition and file-picker filters; added embedded cover extraction for Vorbis/Opus and APE/WMA tags, with embedded art preferred over sidecars.
- Preserved the 62x62 cover icon and 84px playlist row sizing already present in the old UI.
- Added an offline installer build path, VLC SHA-256 verification, pip bootstrap and a frozen-EXE startup smoke-test mode.
- Added an Internet Archive online-music tab. Search results are filtered to CC BY / CC BY-SA / Public Domain / CC0 licenses and streamed by URL through the shared LibVLC engine; no music files are downloaded.
- Added an editable hotkey panel with duplicate/reserved-combination validation and native key routing when the VLC video HWND has focus.

## Existing functionality found in the old code

- LibVLC playback engine, video surface/fullscreen code, crossfade implementation, seek handling, playback rate, shuffle/repeat, playlist and library persistence, resume prompts, sorting, nine original visualizer modes and ten color palettes.

## Not implemented yet

- A separate global interface-transparency control (the existing opacity control only applies to Mini Player).
- Additional online providers such as Jamendo, SoundCloud and Audius; Internet Archive is the first integrated source.

## Not yet proven by runtime tests

- Audible crossfade quality and absence of clicks on physical audio hardware.
- Windows master-volume/mute round-trip on the user's Windows 11 device.
- WASAPI device compatibility and visualizer behavior during long sessions.
- Actual playback of every listed codec/container.
- LibVLC HWND fullscreen transitions on the user's GPU/driver.
- Successful completion and launch of the final offline installer on a clean Windows 11 x64 machine.

## Release gate

A feature is not accepted merely because its UI exists. The release gate is: Windows CI passes, the frozen EXE smoke test passes, the offline installer is produced, and the listed playback/volume/fullscreen regression checks are run on a real Windows 11 machine.
