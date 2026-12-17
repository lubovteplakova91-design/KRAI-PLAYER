# KRAI ARCHITECTURE

**Architecture baseline under review:** root-level Python sources at KRAI-PLAYER @ 210bdb5230d41a14aa0f49fd4738a2e7c1b3d8e5  
**Target architecture:** Windows 11 x64, PySide6 UI, LibVLC media engine, PyInstaller + Inno Setup  
**Status:** architecture proposal after static audit; not yet implemented or runtime-validated.

## 1. Existing implementation observed

The uploaded baseline is a collection of root-level modules:

- main.py — application entrypoint / single-instance forwarding.
- main_window.py — large KraiMainWindow, VideoSurface, FullscreenWindow, volume and page orchestration.
- engine.py — KraiPlaybackEngine with LibVLC player, audio EQ, track controls and crossfade secondary player.
- audio_visualizer.py — WASAPI loopback worker with NumPy FFT.
- widgets.py — custom buttons, splash, playlist widgets and 32-band visualizer.
- metadata.py — Mutagen metadata/artwork and library scanner.
- database.py — SQLite library, playlists, settings and playback progress.
- theme.py — Premium Silver QSS and ten palette definitions.
- build_windows.ps1 / KRAI_Setup.iss — offline-build and installer scripts.

**Structural defect:** main.py imports package paths under krai_player/, but baseline Git tree contains only root files and no krai_player/ package. main_window.py also uses relative imports that assume package nesting. The package boundary must be restored deliberately; moving files is a packaging/import correction, not a reason to rewrite media behavior.

## 2. Target module boundaries

The following is a target boundary map. It describes responsibilities, not a mandate to replace all files in one operation.

| Module / package | Responsibility | Must not own |
|---|---|---|
| app/bootstrap | QApplication, single-instance IPC, logging, crash handling, DPI policy, startup | Audio state, video HWND state |
| core/session | One authoritative PlaybackSession, current item, queue, state transitions, repeat/shuffle, progress | UI widgets, VLC native window handles |
| core/audio_engine | Primary LibVLC player for audio/video, transport, rate, EQ, media events | Windows master volume policy, UI |
| platform/windows_audio | Windows Core Audio endpoint master volume/mute adapter; event/poll synchronization | LibVLC per-player gain decisions |
| core/crossfade | Temporary incoming player/transition lifecycle and gain curves | Independent persistent queue or session |
| audio/analysis | One WASAPI loopback capture worker, FFT, bass/mid/high feature values | Playback control or second audio output |
| ui/visualizer | Spectrum/Bass Pulse/Liquid Waves and preserved renderers; animation smoothing; fullscreen visualizer window | LibVLC video HWND |
| core/video_output | Stable VideoSurface lifecycle, LibVLC HWND binding, rebind generation/cancellation | Music now-playing overlay |
| ui/video_controls | Video transport, subtitles/tracks menus, fullscreen controls overlay | Native video rendering |
| core/metadata | Metadata extraction, artwork resolver, codec classification | Playback state |
| core/library | Scan jobs, duplicate control, file provenance and sorting | Deleting media files |
| core/persistence | SQLite migrations, settings, playlists, per-file playback position | UI state |
| online/adapters | Provider-specific search, license metadata, stream URL resolution | Own audio player or duplicate volume/EQ |
| packaging | Pinned dependencies, VLC runtime, PE checks, PyInstaller, Inno Setup | Product runtime logic |

## 3. Playback state and engine ownership

### 3.1 Single authoritative session

A single PlaybackSession/Coordinator is the authoritative source for:

- current media identity and media type;
- queue and active queue index;
- playing/paused/stopped/ended/loading/error state;
- actual position and duration;
- shuffle and repeat mode;
- current rate;
- current online/local source metadata;
- transition state.

All widgets subscribe to state changes. They do not keep independent versions of the current track or volume.

The UI must distinguish **selected row** from **playing row**. Playing-row highlighting is derived from the actual current media identity.

### 3.2 LibVLC player lifecycle

The primary LibVLC media player owns normal audio and video playback. A second LibVLC MediaPlayer may exist only temporarily for a controlled crossfade transition, with explicit start, completion, cancellation, rollback and disposal. That temporary player is not a second application session.

All local and online audio sources are loaded through the same primary engine contract. For URL streams, the adapter resolves a permitted stream URL and the engine creates remote media through LibVLC location APIs; it does not download the media to disk.

### 3.3 State machine

Suggested transitions:

- STOPPED → LOADING → PLAYING
- PLAYING ↔ PAUSED
- PLAYING → ENDED → next queue item / repeat policy
- PLAYING → CROSSFADE_PREPARING → CROSSFADING → PLAYING(new item)
- Any state → ERROR with cleanup and recoverable error details
- PLAYING/PAUSED → STOPPING → STOPPED

Every LibVLC callback is marshalled onto the Qt owning thread. End events carry media identity/generation so a late callback from an outgoing player cannot advance a newer item.

## 4. Windows volume model

The user-visible volume is the Windows master endpoint volume, not a private LibVLC slider that merely resembles it.

Recommended behavior:

1. Windows Core Audio endpoint adapter reads scalar 0.0–1.0 and mute.
2. KRAI slider/numeric label are projections of that endpoint state.
3. KRAI slider writes the endpoint value.
4. Windows volume keys/quick settings update the endpoint; an endpoint notification or reliable polling updates KRAI.
5. The primary LibVLC player stays at unity gain (100%) while system endpoint volume owns final output level.
6. Mute is synchronized at the same endpoint; avoid simultaneous Windows mute and LibVLC mute unless explicitly modelled as separate controls.
7. If endpoint access fails, fallback behavior must be explicit, visibly distinguishable and persisted without silently claiming OS synchronization.

The approximately 2% keyboard step is a product interaction rule. It must not be inferred from whatever Windows currently does on a particular device; it is tested through KRAI keyboard handlers. Hardware keys may be handled by Windows and mirrored from the endpoint.

## 5. Crossfade

Crossfade is a narrowly scoped transition service:

- create an incoming player only when an audio transition is needed;
- prepare media and confirm readiness before changing levels;
- apply one documented transition curve to old and new players;
- cap levels and preserve the master-volume model;
- cancel/settle when the user chooses another target, presses Stop, exits or an error occurs;
- dispose the outgoing player exactly once;
- prevent stale end events from advancing the queue twice.

Do not rewrite crossfade while changing video HWND code. Crossfade tests use controlled player clocks/gain curves first, then physical audio tests for audible clicks/crackle.

## 6. EQ and audio analysis

### 6.1 Equalizer

The LibVLC equalizer instance owns the 10 band gains and preamp. The same EQ parameter set is applied to the primary player and the temporary crossfade player. Presets are data records: name, preamp, ten gains. Custom preset persistence belongs to application settings.

Visual slider positions are not proof of DSP. Acceptance requires a frequency sweep/test tone or an otherwise controlled audible measurement.

### 6.2 Visualizer signal

Baseline contains WASAPI loopback capture and FFT. Preserve this approach unless measurements show it causes a problem; do not introduce a second capture path without a reason.

Desired lifecycle:

- start one capture worker while actual audio playback is active;
- split spectrum into the agreed frequency bands and derive bass/mid/high energy;
- publish immutable signal snapshots to the UI;
- animate at the UI frame cadence with smoothing and peak decay;
- stop/release the recorder on pause/stop/video transition according to the agreed policy;
- join the worker before disposing resources;
- start exactly one worker on resume.

The capture worker must not be the playback engine and must not create another output audio session.

## 7. Visualizer windows and now-playing overlay

Use a visualizer-specific fullscreen host. The video fullscreen overlay must not share music now-playing behavior by default.

The fullscreen title widget receives only the track title and uses a small top-right text treatment without a frame. It must have a bounded geometry policy (elide or responsive font) to prevent clipping. It must not contain artist metadata.

When transferring the visualizer widget into fullscreen, retain and restore:

- original parent and layout index;
- original fixed/min/max height constraints;
- original host visibility;
- visualizer style and current signal;
- window maximized/normal state.

All transitions must be idempotent and safe when invoked repeatedly. A close/exception path must restore the widget even if fullscreen setup was interrupted.

## 8. Video output and HWND architecture

### 8.1 Stable native surface

LibVLC remains attached to one stable VideoSurface HWND. Prefer fullscreening/resizing the existing top-level player window and keeping the same video child HWND, as the baseline attempts to do. Do not casually reparent the native video surface to a new fullscreen QWidget; native child windows can remain above former parents or be clipped incorrectly.

### 8.2 Explicit binding controller

Create a small VideoOutputController that records:

- QPointer/reference to the current VideoSurface;
- native HWND and surface generation;
- last known geometry, DPI and monitor;
- current mode (windowed/fullscreen/hidden/closing);
- pending rebind timers/callback generation;
- binding state and error details.

On surface recreation/WinIdChange, validate the new window and bind once. A pending callback carries the generation token and does nothing if the token or mode no longer matches. On entering fullscreen, cancel or invalidate pending windowed rebind jobs. On exit, schedule one controlled rebind/geometry settle path.

### 8.3 Evidence of displayed frames

A nonzero HWND, get_hwnd() result or LibVLC has_vout() is not sufficient. Validation requires observable frames: screenshot/frame capture, test clip with expected changing frame markers, or a supported LibVLC video callback diagnostic. Test both sound and image; audio-only output is a failure.

Check WA_NativeWindow, ancestor native-window behavior, WS_CLIPCHILDREN, child HWND relationships, DPI scaling, geometry and native-window destruction/recreation. Do not add WA_DontCreateNativeAncestors or other flags without a targeted regression test.

### 8.4 Video controls

The transport controls are a non-rendering overlay separate from LibVLC's video HWND. Cursor tracking shows the panel only near the lower screen region and hides it after idle. It must not remain permanently visible or block the whole frame.

## 9. Online provider adapters

Each provider is an adapter with a common contract:

- search(query, filters) → normalized metadata records;
- resolve_playback(record) → permitted stream URL + attribution/license/expiry metadata;
- provider capability and rate-limit errors;
- no media file download to user's library;
- explicit provider terms and supported license policy.

Only adapters with documented permission for in-app streaming are enabled. Search results alone do not satisfy ONL acceptance. All resolved streams enter the same PlaybackSession/LibVLC engine and share volume, EQ, visualizer, transport and queue.

## 10. Library, artwork and persistence

- Database owns library records, playlists, user settings and per-item progress.
- Filesystem scanner uses stable normalized paths and size/mtime cache, avoids duplicate indexing and never deletes source files during playlist/library clearing.
- ArtworkResolver priority: approved metadata/sidecar paths and embedded art (APIC, covr, FLAC pictures, Vorbis/Opus metadata, WMA/ASF); validate image bytes and MIME; preserve aspect ratio; use KRAI logo fallback.
- Playlist clear only clears active list membership/queue; it never deletes library files or folders.
- Schema changes use explicit, versioned SQLite migrations.
- Resume state is per media item and offers Resume/Start Over according to the persisted preference.

## 11. UI and settings

- Keep Premium Silver / Apple Glass as default.
- Keep existing palettes and gradients; five named themes and ten palette variants remain distinct requirements.
- Theme/opacity/scale/visualizer size/hotkeys/EQ/transport preferences are persisted in one settings service.
- Music, Video, Settings and Playlists remain first-class sections.
- Developer label remains «Иван Комиксов».
- Mini Player must be a true compact controller over the same session, not a second playback engine. It may be a separate top-level window, but it does not own player state.

## 12. Package layout and build architecture

The baseline import tree must be reconciled before runtime changes:

- either establish a real krai_player package with core/ui/platform/providers subpackages and move modules preserving history;
- or change imports consistently to the flat layout.

Do not mix flat modules with package-relative imports.

CI should run tests with the exact selected interpreter, for example python -m pytest. The release builder must use one authoritative path for generating assets, bundling VLC runtime/plugins, adding all dependencies, verifying RTSSHooksCompatibility in the final EXE, building Inno Setup installer, smoke-testing frozen EXE and uploading the artifact.

Pin runtime/tool versions and verify downloaded critical binary hashes against a current authoritative checksum source. A CI pass must fail closed if an artifact is missing or a build step is skipped.

## 13. Branch and migration policy

- KRAI-PLAYER is the audited original baseline; keep read-only until review/approval of the audit.
- audit-documentation contains only audit documentation added on top of that baseline.
- repair-audio-core is an unmerged experimental work branch. Its code changes require diff review and test evidence before any cherry-pick.
- exe-bootstrap is a separate bootstrap/MVP experiment, not the original player.
- Migration must preserve the baseline visualizer modes, video surface lifecycle, crossfade, playlists, library DB, theme and controls unless a requirement-specific regression test proves a change is required.

## 14. Architecture decisions still open

These are not silently assumed:

1. Whether master volume is endpoint-wide (as currently specified) or per-application session volume. User requirement currently says Windows system master volume; retain that unless explicitly changed.
2. Whether WASAPI capture must terminate on mute as well as pause, and whether a zeroed signal or a stopped capture is expected when mute comes from another app.
3. Which online provider APIs/streams currently permit the required free in-app playback.
4. Whether crossfade is permitted for online streams with expiring/authenticated URLs.
5. Which exact video codecs/resolutions/DRM constraints are in the support matrix.
6. Whether fullscreen uses one host window across multiple monitors or an independently selected target monitor.

Any decision must cite source/technical evidence and must not weaken a stated user requirement without explicit approval.
