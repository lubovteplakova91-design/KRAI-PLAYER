# KRAI TEST PLAN

**Baseline:** KRAI-PLAYER @ 210bdb5230d41a14aa0f49fd4738a2e7c1b3d8e5  
**Target:** Windows 11 x64  
**Rule:** a test is PASS only when its stated observable result is checked. Source inspection and compileall are separate evidence levels.

## Evidence levels

| Level | Evidence | What it proves | What it does not prove |
|---|---|---|---|
| L0 | Static source inspection | A code path or UI element appears in source | Importability, behavior, audible/visible output |
| L1 | Python compileall | Syntax compiles | Correct imports, runtime behavior |
| L2 | Automated unit/integration test | The tested contract passes in the test runner | Hardware/device compatibility or full UX |
| L3 | Frozen EXE smoke test | Packaged EXE starts, initializes Qt and bundled modules | Audio quality, displayed frames, full control behavior |
| L4 | Windows 11 manual/hardware test | Observable behavior on target OS/device | Other GPU/audio-driver combinations not tested |
| L5 | Clean-machine install/acceptance | Installer, dependencies and workflows work on a clean target | All codecs and devices unless explicitly covered |

No requirement can be marked DONE based only on L0 or L1.

## Test environment to record for every run

- Windows edition/build and x64 architecture.
- GPU model/driver; monitor count, resolution and DPI scale.
- Audio endpoint model, sample rate, output mode and Windows master-volume value.
- Keyboard model and available media keys.
- LibVLC version and exact VLC runtime folder/hash.
- Python/build tool versions for CI.
- Git branch, commit SHA, workflow run ID, artifact SHA-256.
- Test media file name, container, codec, duration and expected output.

## Automated test suites

| Test ID | Covers requirement IDs | Test | Acceptance |
|---|---|---|---|
| TST-BOOT-001 | PRJ-002, BLD-014, BLD-015 | Import application entrypoint and production UI package from clean checkout | No missing package/relative-import error; correct actual window class imports |
| TST-BOOT-002 | BLD-014 | Install requirements and test dependencies on Windows runner | All dependencies install; pytest is invoked using the same interpreter (python -m pytest) |
| TST-BOOT-003 | BLD-006, BLD-011 | Compile/import all package modules and resolve asset paths | Compile succeeds; all expected runtime resources resolve |
| TST-DB-001 | AUD-067, AUD-075, AUD-076, AUD-088 | Add duplicate media and playlist entries; remove/clear list; reopen DB | No duplicate; source file remains; expected playlist and progress persistence |
| TST-META-001 | AUD-077–AUD-087, AUD-097 | Fixture-based metadata/artwork tests for APIC, covr, FLAC pictures, Vorbis, Opus, WMA and sidecars | Correct cover bytes selected; invalid/missing art falls back to KRAI logo; aspect ratio preserved |
| TST-EQ-001 | AUD-058–AUD-063 | Verify 10-band parameters, 13 named preset definitions, preamp limits, custom preset persistence | Correct parameter arrays restored and passed to LibVLC; sound test is still required separately |
| TST-VOL-001 | AUD-018–AUD-030, AUD-043 | Mock Windows endpoint adapter and validate range/clamping, get/set/mute/poll state | Values and mute mirror endpoint exactly; no double attenuation |
| TST-KEY-001 | AUD-031–AUD-045 | Qt key event tests including press, hold, release, focus targets and shortcut conflict validation | One Space transition per physical press; required N/P/Ctrl+M/Ctrl+O action mapping |
| TST-SEEK-001 | AUD-046–AUD-052 | Fake clock/player position while dragging music and video seek sliders | Timer does not overwrite drag; each slider owns independent seeking state; elapsed/remaining toggle formats correctly |
| TST-CROSS-001 | AUD-053–AUD-057 | Simulated player clocks/volume curves, abort and completion paths | Curves are monotonic and bounded; no orphan transition player; failure rolls back safely |
| TST-QUEUE-001 | AUD-005–AUD-013, AUD-064–AUD-076 | Queue ordering, shuffle/repeat, next/previous, play-all, duplicates, active-row marker | Queue index and highlighted row always match actual current media |
| TST-VIS-001 | VIS-001–VIS-016, VIS-036 | Feed deterministic synthetic FFT bands and bass impulses into renderer/analysis boundary | Spectrum/bass/liquid modes respond to the expected bands; pause stops capture; resume restarts one worker |
| TST-VIS-002 | VIS-017–VIS-035 | Qt window geometry, resize, Esc, repeated open/close, style switching | Visualizer fills the active screen, restores exact parent/layout/height, no stale window or duplicate timer |
| TST-VID-001 | VID-001–VID-046 | UI/engine tests for queue, subtitles, tracks, speed, resume and series order | State/selection/position and actions match the selected video |
| TST-VID-002 | VID-049–VID-063 | Native surface lifecycle tests with HWND generation token and mocked Win32 calls | Only the active HWND is bound; stale timers are ignored; lifecycle transitions have deterministic rollback |
| TST-ONL-001 | ONL-001–ONL-026 | Adapter contract tests using fixture API responses and a legal-license allow/deny set | Each result includes permitted stream URL, source, attribution/license and playable metadata |
| TST-ONL-002 | ONL-014–ONL-023, AUD-014 | Shared-engine stream tests with local test HTTP server | Online stream uses the same primary engine/queue/volume/EQ/visualizer boundary; no media file saved |
| TST-BUILD-001 | BLD-001–BLD-020 | Windows build pipeline, bootloader PE export verification, VLC checksum, PyInstaller, Inno Setup | All build stages complete; artifact exists and checksum is recorded |
| TST-EXE-001 | BLD-002–BLD-015 | Run frozen EXE with controlled smoke-test argument on Windows runner | Process starts, initializes UI, LibVLC and packaged resources, exits cleanly |
| TST-INSTALL-001 | BLD-007–BLD-017 | Install/uninstall on clean Windows 11 VM without Python/VLC | Start menu/desktop associations and uninstall behave as specified |

## Manual Windows 11 acceptance scenarios

These are mandatory release tests. Record a screen recording/log and exact machine information. Repeat fullscreen and section-switch tests at least 10 consecutive times, not just once.

### MAN-AUD-01 — audio, Windows volume and keyboard

Covers AUD-001–AUD-063.

1. Launch the installed KRAI PLAYER and note the Windows master-volume value.
2. Start a known MP3, then FLAC and WAV; confirm audible playback.
3. Change volume from Windows quick settings and from the volume keys.
4. Verify the KRAI slider and numeric value follow the actual endpoint.
5. Change volume in KRAI and verify Windows master volume changes to the same value.
6. Press Up/Down once and verify the agreed ~2% step. Repeat while held and record the step sequence.
7. Test Mute and restore; compare Windows mute and KRAI state.
8. Tap Space once; wait; tap again. Hold Space and verify exactly one transition for each press.
9. Test N, P, Ctrl+M, Ctrl+O and hardware Play/Pause/Next/Previous.
10. Switch tracks with crossfade enabled/disabled. Record audible clicks, gaps, overlaps and unexpected level changes.

**PASS:** audible stream changes match UI state, actual Windows endpoint and indicator remain in sync, hotkeys act once, and no click/crackle/double playback is audible.

### MAN-AUD-02 — seek, EQ, playlist, covers and resume

Covers AUD-046–AUD-098.

1. Drag music seek slider while position timer is running; repeat in video.
2. Toggle elapsed/remaining time in normal, fullscreen and Mini Player modes.
3. Load each of the 13 EQ presets; use a test tone/sweep to verify actual frequency changes.
4. Create a custom EQ preset, restart app, reload it and compare settings and sound.
5. Add multiple files and a folder; drag files from Explorer; repeat an item to test duplicate protection.
6. Sort by date, artist and title; play a middle row and confirm current-row marker follows actual playback.
7. Clear the current playlist; check original files, folders and library remain untouched.
8. Test embedded/sidecar artwork for MP3, M4A, FLAC, OGG, OPUS and WMA; confirm 62×62 image and 84px row.
9. Close/reopen a track with saved position; choose Resume and Start Over separately.
10. Open Mini Player and verify it controls the same playback state/volume/seek.

**PASS:** no file is removed by playlist operations; all metadata/cover fallbacks are correct; seek and row highlighting track actual playback; persisted settings survive restart.

### MAN-VIS-01 — KRAI Immersive Visualizer

Covers VIS-001–VIS-037.

1. Play a bass-heavy track, speech, piano and high-frequency test sweep.
2. Switch Spectrum, Bass Pulse and Liquid Waves while audio is playing.
3. Confirm bass impulses create corresponding pulse amplitude; pause and verify capture stops; resume and verify one capture worker restarts.
4. Cycle all preserved visualizer styles and color palettes.
5. Enter fullscreen by button, exit with Esc; repeat by double-click.
6. Run fullscreen on each monitor/resolution/DPI setup; resize/restore the main window.
7. Confirm no blank regions, stale dimensions, cut-off animation, black rectangles or frozen visualizer.
8. Confirm only the small track title appears at top right; no artist or large control panel is permanently shown.
9. Open/close fullscreen 10 consecutive times, including while changing visualizer style.

**PASS:** observed animation tracks the actual audio, bass reaction matches the music, fullscreen fills the monitor, overlay meets the exact title-only layout and all cycles restore the original UI.

### MAN-VID-01 — video fullscreen and control panel

Covers VID-001–VID-063.

1. Test at least two video codecs/containers and multiple resolutions/aspect ratios.
2. Enter fullscreen by double-click and by button; exit using Esc and double-click.
3. Verify actual frames fill the monitor; sound without picture is a FAIL.
4. Move the pointer to the bottom; confirm controls fade in. Stop moving; confirm they fade out.
5. Seek while playing and paused; test audio language/track and internal/external SRT/ASS subtitles.
6. Test speed, aspect ratio, scaling and every implemented image adjustment.
7. Test A–B repeat, frame step and screenshot where implemented.
8. Reopen video at saved position; test Resume and Start Over.
9. Play a folder of naturally named episodes; verify next-episode order and auto-play setting.
10. Inspect Windows child HWND, surface geometry, DPI, RTSS behavior and exported RTSSHooksCompatibility value in the final EXE.
11. Repeat fullscreen transition at least 10 times with the same test clip.

**PASS:** frames remain visible, correctly sized and correctly parented; no stray video window/overlay; controls behave as specified; all native-handle checks pass.

### MAN-SWITCH-01 — Music / Video / Visualizer state preservation

Covers AUD-016–AUD-017, VIS-037, VID-058–VID-063.

1. Start music; enter visualizer fullscreen; exit by Esc.
2. Open Video; start video; enter fullscreen; exit.
3. Return to Music; confirm the same track and expected position.
4. Reopen visualizer fullscreen and switch style during playback.
5. Repeat the whole sequence 10 times.
6. Monitor audio-device sessions, worker thread count, Qt timers/windows and LibVLC player count.

**PASS:** no lost state, dead surface, black video, duplicate stream, orphaned window/thread/timer, or stale HWND rebind.

### MAN-ONLINE-01 — licensed online streaming

Covers ONL-001–ONL-026.

1. Search by title and by artist from each enabled adapter.
2. Inspect source, attribution and license for each result.
3. Start a result; verify sound is rendered inside KRAI and no audio file is downloaded.
4. Change Windows/KRAI volume, mute, EQ and visualizer during playback.
5. Add two results to queue; test Next/Previous, transition and error behavior.
6. Disconnect network during playback and reconnect.

**PASS:** only permitted streams are returned, the same engine path/controls are used, queue is consistent and network errors recover safely.

## Current baseline test evidence

| Run | Branch/commit | Result | Interpretation |
|---|---|---|---|
| 49809011166 | KRAI-PLAYER / 210bdb5 | FAILED | Dependency install completed; pytest command was not found. Test/build steps did not run. |
| 49820467330 | repair-audio-core / 31a4aaa | FAILED | In that unmerged experimental branch, 14 tests passed; offline builder then failed on VLC archive SHA-256. This is not a baseline pass or a release. |
| 49820952580 | repair-audio-core / later experimental commit | CANCELLED during setup | No test/build result can be inferred. |

## Exit criteria

- No critical requirement remains BROKEN or MISSING.
- All core AUD/VIS/VID/ONL tests pass.
- Windows 11 manual scenarios MAN-AUD-01 through MAN-ONLINE-01 pass, with logs/evidence.
- Clean installer test passes.
- Every PASS is linked to exact commit SHA, workflow run/build number and test evidence.
- All other statuses remain explicit; do not silently convert UNVERIFIED to DONE.


## Implementation-foundation evidence update

Workflow run: 49823577534 (Windows 11 GitHub-hosted runner, Python 3.11 x64).
- Dependency installation: PASS.
- Package compile step (`python -m compileall -q main.py krai_player`): PASS.
- Automated smoke tests (`python -m pytest -q`): PASS, 3 tests.
- PyInstaller build step: still running when this update was recorded.
- The tests currently cover the entrypoint, actual `KraiMainWindow` import and audio/video/unknown extension classification. They do not cover actual media playback or Windows hardware.


## Additional tests added on implementation-foundation

| Test file | Coverage | Observable contract |
|---|---|---|
| `tests/test_settings.py` | AUD-026, AUD-027, AUD-050 | First-run volume is 50%; keyboard step is 2%; elapsed display is the default setting. |
| `tests/test_equalizer.py` | AUD-060 | Exact thirteen preset names, ten bands each, bounded gain and preamp. |
| `tests/test_visualizer_worker.py` | VIS-013–VIS-015 | Fake loopback recorder exits and closes its context on stop; engine mute/pause/stop paths request shutdown. |
| `tests/test_visualizer_overlay.py` | VIS-025–VIS-028 | Offscreen Qt test for title-only top-right overlay and long-title layout. |
| `tests/test_time_display.py` | AUD-050, AUD-052 | Elapsed/remaining formatter and zero/unknown-duration boundaries. |
| `tests/test_app.py` | PRJ-002, BLD-014 | Real package imports and root compatibility wrappers resolve to canonical classes. |

### Offline installer evidence

Workflow 49824621659 on commit `ad40d4feed4474948ca1a1849a4b50cac521bcc4` completed successfully:
- compileall passed;
- 4 tests passed in 1.20s;
- custom bootloader and final EXE both passed RTSS export verification;
- VLC runtime was copied and Inno Setup produced a 277.0 MB offline installer.

This evidence predates the latest EQ, WASAPI, title-overlay, Ctrl+M and elapsed-time changes. It also predates the new frozen-EXE `--smoke-test` step. A new CI run for the current branch is pending. No install/uninstall, audio playback, video-frame or real WASAPI acceptance is implied.


| `tests/test_video_controls.py` | VID-026–VID-032 | Fake LibVLC player verifies frame-step, snapshot, aspect-ratio, zoom clamping, and image-adjustment calls. |
| `tests/test_time_display.py` | AUD-050, AUD-052 | Tests elapsed/remaining output and boundary conditions. |
| `tests/test_visualizer_worker.py` | VIS-013–VIS-015 | Tests that capture exits and releases the recorder on pause/stop/mute. |

Additional UI behavior added since the previous test-plan revision:
- Ctrl+M toggles the same compact Mini Player used by the toolbar.
- Clicking the elapsed-time label toggles elapsed/remaining display; the chosen mode is persisted and shared with compact mode.
- Video context menu now includes A–B repeat markers, single-frame advance, PNG snapshot, aspect ratios, zoom, brightness, contrast and saturation.

All these latest tests are pending in the current Windows CI run. Passing mocked API tests will not replace real video/audio hardware acceptance.


## Release candidate automation additions — krai-release-20261216

The candidate workflow now performs these checks on branch pushes, after source compilation and pytest:
1. Build the frozen application and offline Inno Setup installer.
2. Run the existing frozen `--smoke-test` path in `build_windows.ps1`.
3. Install `release/KRAI_Setup.exe` silently into a runner-local test directory.
4. Verify `KRAI_PLAYER.exe`, `vlc/libvlc.dll` and `vlc/plugins` in the installed layout.
5. Launch the installed executable and confirm it remains alive for 10 seconds.
6. Run the Inno Setup uninstaller silently and confirm the install directory is removed.
7. Upload the installer artifact only if every prior step succeeds.

Added `tests/test_shortcuts.py`:
- N/P route to the common next/previous handlers when no text editor owns focus.
- N/P do not steal typed characters from QLineEdit, QTextEdit or QPlainTextEdit.

Evidence level for these new checks will be L2 (shortcut unit tests), L3 (frozen EXE startup) and L5 (runner-local install/launch/uninstall simulation) only after the current candidate workflow completes successfully. The runner simulation is not a clean physical Windows 11 PC and does not replace L4 hardware/manual tests.


## MAN-VID-UI-REG-01 — Video / Music / Fullscreen UI regression

Covers PRJ-006, PRJ-009, UI-011, UI-014–UI-016 and VID-049–VID-063. This suite is mandatory after any change to QStackedWidget, VideoSurface, fullscreen ownership, window geometry, or music-page widget parenting.

### Required scenarios

1. Cold launch → Video; verify page index, VideoSurface geometry, actual HWND and the two video action rows on first show.
2. Cold launch → Music → Video; verify the music widgets remain in the Music page and LibVLC is rebound to the visible VideoSurface.
3. Video → Music → Video; repeat 20 cycles, retaining the native parent and forcing a same-HWND LibVLC rebind after each return.
4. Video → Fullscreen → Music → Video; verify fullscreen controller/controls are torn down before Music is shown, then verify a fresh Video bind after return.
5. Video → Fullscreen → Exit → Fullscreen; repeat at least 20 cycles and compare surface/page rectangles and HWND identity.
6. Video → Video library / playback queue interaction → Video; verify toolbars and list-panel visibility do not leave the page in an intermediate layout.
7. Video → next/previous episode → Fullscreen; verify media replacement does not invalidate the fullscreen target or hide controls.
8. Minimize and restore while fullscreen; verify controller and lower transport overlay are restored, timers restart once, and the panel returns to the bottom of the owner window.
9. Alternate Music/Video repeatedly at compact and wide window sizes; verify both video action rows reflow from the final panel width and the music splitter never reparents into Video.
10. Close and restart the application; verify startup selects Video, the Video layout is complete on first display, and no visualizer/equalizer widget is a descendant of VideoPage.

### Automated acceptance coverage

- tests/test_video_output_lifecycle.py: native surface identity, generation/path guards, forced rebind, page round-trips, 20 fullscreen cycles, episode replacement, controls overlay positioning/auto-hide/restore, and first-show layout sync.
- tests/test_video_output_lifecycle.py: builder-level ownership check confirms NeonVisualizerWidget, EQ and MusicPlaylist remain inside MusicPage and are absent from VideoPage.
- CI runs with QT_QPA_PLATFORM=offscreen. These tests verify Qt layout/visibility contracts and mocked LibVLC bind calls, not actual visible frames or Z-order on physical Windows.

### Required Windows 11 x64 manual acceptance (L4/L5)

Use a real video with moving frames and a visible bottom transport overlay. Capture a screen recording for scenarios 1–10. Record Windows version/build, display resolution, scaling/DPI, monitor count, exact app SHA, installed LibVLC version and logs containing main HWND, VideoSurface HWND, LibVLC-bound HWND, page/surface rectangles, screen/DPR and has_vout.

**PASS:** all ten sequences complete without needing a corrective tab switch; the same visible surface owns LibVLC output; the bottom panel stays aligned, responds to the bottom mouse hot-zone, all buttons and seek work, and the overlay auto-hides/reappears. Music EQ/visualizer remain Music-only. Install, launch and uninstall the exact candidate installer successfully.

**Evidence rule:** offscreen CI and a runner-local install/start/uninstall are L2/L3/L5 runner evidence only. They do not satisfy L4 physical Windows 11 frame rendering, audio output, real Z-order, DPI or interaction acceptance. Do not mark related IDs DONE/VERIFIED until the manual evidence is attached to the exact SHA.
