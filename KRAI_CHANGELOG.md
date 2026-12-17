# KRAI CHANGELOG

All entries distinguish source edits, documentation edits, automated tests and target-device tests. A commit existing in GitHub does not imply the feature was accepted.

## 2026-12-16 — Initial source audit

### Audited baseline
- Repository: lubovteplakova91-design/KRAI-PLAYER
- Default branch: KRAI-PLAYER
- Baseline commit: 210bdb5230d41a14aa0f49fd4738a2e7c1b3d8e5
- Baseline commit message: Add files via upload
- No ZIP file was found in the repository tree. The audit uses the extracted/root-level source files uploaded to GitHub.
- The baseline branch was not modified by the audit documentation work.

### Confirmed blockers and gaps
- Main entrypoint imports krai_player.core/ui package paths, but that package tree is absent from the baseline tree.
- Root-level main_window.py uses package-relative imports that assume package nesting.
- Baseline test asks for main.KraiPlayer; main.py does not expose that symbol.
- requirements.txt omits pytest, and baseline Windows Actions run 49809011166 failed because pytest was not recognized. Build and artifact steps were skipped.
- build_windows.ps1 points Inno Setup to installer/KRAI_Setup.iss, but the baseline contains KRAI_Setup.iss only at repository root.
- Seven EQ presets found instead of thirteen.
- Keyboard shortcut source contains Space, arrows, Ctrl+Left/Right, PageUp/PageDown, M, F and Esc; N/P/Ctrl+M/Ctrl+O were not found in the main shortcut set.
- Startup volume fallback is 80%; keyboard Up/Down path uses 5% increments.
- Online music adapters/tab were not found in the baseline branch.
- Fullscreen visualizer passes both title and subtitle/artist to its now-playing overlay.
- WASAPI worker continues reading loopback blocks while inactive/paused and only decays the signal; the requested recorder stop lifecycle is not present.
- Delayed video-output rebind callbacks are created with QTimer.singleShot and are not tracked/cancelled as a group.
- Video runtime frame visibility, actual HWND validity, audio quality and physical Windows 11 behavior remain unverified.

## Previous experimental work — repair-audio-core (NOT ACCEPTED)

Before this complete source audit, an experimental branch named repair-audio-core had already received a series of code changes. These are recorded so they are not confused with the original baseline or treated as approved work.

Work observed in that branch includes:
- Repackaging root modules into a krai_player/core and krai_player/ui package tree.
- Added six EQ preset definitions to reach thirteen, and edits toward preamp/user presets.
- Changed volume default to 50% and edited Windows mute/keyboard behavior.
- Added editable hotkey settings and additional native key routing.
- Added elapsed/remaining time toggle.
- Reworked Mini Player toward a separate controller window.
- Added additional visualizer renderers.
- Modified WASAPI worker pause lifecycle.
- Added an Internet Archive online search/streaming draft on the shared LibVLC path.
- Modified Windows CI/build scripts and added a smoke-test mode.
- Added preliminary implementation-status documentation.

**Acceptance status:** none of these edits is accepted by this master audit. They require a diff review against baseline, targeted regression tests and Windows 11 runtime tests. The experimental branch is not merged into KRAI-PLAYER.

### Experimental build evidence
- Workflow run 49820467330 on experimental commit 31a4aaa reported 14 tests passed, then failed in the offline builder at VLC archive SHA-256 verification. It did not produce an accepted installer.
- Workflow run 49820952580 was cancelled during setup; no test/build outcome can be inferred.
- Latest observed repair-audio-core head at this audit snapshot: f507166d5f17d068becbb42bc51b1aee24ad7315.
- These results are not evidence that the baseline application works or that a user-ready EXE exists.

## Separate bootstrap experiment — exe-bootstrap (NOT ACCEPTED)

- Branch: exe-bootstrap
- Latest observed head: 6895d1acaafee50ca80cde7fc90e5c9a3cc36c95
- This is a separate small bootstrap/MVP implementation, not a verified restoration of the original KRAI PLAYER.
- Do not merge it into the original project without a separate code and feature review.

## 2026-12-16 — Audit documentation branch

Documentation-only branch created from the original baseline:
- Branch: audit-documentation
- Base: KRAI-PLAYER @ 210bdb5230d41a14aa0f49fd4738a2e7c1b3d8e5
- KRAI_MASTER_SPECIFICATION.md — commit e644356808ec8d6fd05a1ce31a38d1e699849a98
- KRAI_DEVELOPMENT_TRACKER.md — commit ac91d19b3f772eaaf33a84e1ddf10bcee7587ca0
- KRAI_TEST_PLAN.md — commit 91af9c5b613ef6bcad14226797eec255aba1aaf6
- KRAI_ARCHITECTURE.md — commit 4dad8f08143c0bd8d4e02cb351490b72cd652783
- KRAI_CHANGELOG.md — added on this documentation branch; this entry is maintained as append-only history.

No application source files were edited in this documentation branch.

## Release record

No accepted Windows 11 x64 KRAI PLAYER release or offline installer is recorded by this changelog. The next release entry must include:
- source commit SHA;
- workflow run ID and final conclusion;
- installer and artifact SHA-256;
- automated test results;
- real Windows 11 acceptance results;
- known limitations and rollback reference.


## 2026-12-16 — Package and CI foundation (implementation-foundation)

- Created branch `implementation-foundation` from `audit-documentation`; default/original branch `KRAI-PLAYER` remains untouched.
- Added canonical package files under `krai_player/core/` and `krai_player/ui/`, plus package initializers. The code is copied from the baseline root-level modules; this is a structural repair, not a feature-completion claim.
- Replaced placeholder test that referenced nonexistent `main.KraiPlayer` with import test for the actual `KraiMainWindow`, plus audio/video/unknown extension classification checks.
- Updated Windows CI to install pytest explicitly, run `compileall`, and invoke `python -m pytest -q`.
- CI run 49823577534 was created and was still queued at the time of this entry. No test pass is claimed yet.
- No Windows 11 GUI, audio endpoint, LibVLC playback, visualizer, or native video HWND acceptance has been performed.
- No requirement is marked DONE by this change.


## CI milestone — package build artifact (not a release)

- Workflow run: 49823577534 on commit `34d4e6e68ddb839a032c281a23501ac4f3a85a60`.
- Result: SUCCESS. `compileall` passed, `pytest` reported 3 passed in 0.49s, and PyInstaller completed.
- Artifact: `KRAI-PLAYER-windows-x64`, 51,550,655 bytes.
- Artifact SHA-256: `579fa4771ece600a0a79a0ad5b1ad5c40cd9c440a50f588271fd3e284d0f6d2a`.
- Limitation: this earlier workflow run used the simple PyInstaller step. It did not prove bundled VLC, RTSS export, offline installation, app startup, audible playback, or video output. Do not distribute as a release.
- The workflow has since been changed to run `build_windows.ps1` and upload `release/KRAI_Setup.exe`. The updated workflow is being checked in the draft PR; its result is pending.


## 2026-12-16 — Audio settings and packaging smoke-test work

- Added `DEFAULT_VOLUME = 50` and applied it to new-library settings, engine fallback, and initial volume UI values. Existing saved volume is preserved.
- Added `KEYBOARD_VOLUME_STEP = 2` for Up/Down in Qt and native key handling.
- Added all thirteen EQ presets required by the specification: Flat, Bass, Rock, Pop, Jazz, Classical, Electronic, Hip-Hop, R&B, Vocal, Dance, Reggae and Podcast.
- Added Preamp UI and persisted user-defined EQ preset save/select/delete behavior.
- Added automated structural tests for EQ preset definitions and first-run volume defaults. Latest CI is pending; no DSP listening test is claimed.
- Replaced root module duplicates with compatibility re-export wrappers to the canonical package.
- Added `--smoke-test` mode and integrated a frozen EXE startup test into `build_windows.ps1`. It validates process startup and LibVLC player creation, not audible playback.


## 2026-12-16 — Visualizer capture lifecycle and title overlay

- Reworked WASAPI loopback lifecycle so pause/stop/mute request recorder shutdown rather than continuing to read blocks and merely decaying bars.
- Resume/unmute starts a new worker after the previous recorder exits; engine release uses the same bounded stop path.
- Added mocked tests for recorder context closure and engine stop paths.
- Changed fullscreen visualizer overlay to title-only, small, top-right, no artist, no card; long text wraps. Added offscreen layout test.
- Runtime capture quality, actual system loopback devices, and FPS remain unverified.


## Offline installer CI milestone — successful, not yet release-accepted

- Workflow run 49824621659, commit `ad40d4feed4474948ca1a1849a4b50cac521bcc4`: SUCCESS.
- Automated tests: 4 passed in 1.20s; compileall passed.
- RTSS export verified in both custom PyInstaller bootloader and final `KRAI_PLAYER.exe`: `RTSSHooksCompatibility = 0x00000000`.
- VLC runtime bundled; Inno Setup successfully produced `release/KRAI_Setup.exe` (277.0 MB).
- Artifact ID: 17012174633; SHA-256 of uploaded artifact archive: `79e6460051ebcdcf51e77d6dbac6412730debccc9c0d5ffe232f9d653fd79f0b`.
- This build predates the later EQ/WASAPI/visualizer/time-display edits and predates the `--smoke-test` integration. It does not prove EXE startup, installation on a clean Windows 11 machine, audible playback, or visible video frames.


## 2026-12-16 — Release candidate branch krai-release-20261216

- Candidate branch created from `implementation-foundation`, not from `exe-bootstrap`. This preserves the canonical `krai_player/core` and `krai_player/ui` package, existing online provider adapters, expanded tests, and offline installer build path.
- Added N and P track navigation shortcuts plus Ctrl+O file-open shortcut. N/P are guarded so they do not steal input while a QLineEdit/QTextEdit/QPlainTextEdit has focus.
- Added `tests/test_shortcuts.py` for the navigation action and text-editor focus guard.
- Changed CI to compile all Python sources, build the offline installer on branch pushes, silently install it, verify the installed executable and VLC DLL/plugins, launch it for a 10-second startup check, uninstall it, and only then upload the installer artifact.
- Candidate PR: #4, draft, targeting `KRAI-PLAYER`.
- Candidate head at this changelog entry: `56bd394d75cbc96e859499372e7755c68edfde30` (the subsequent documentation commit will advance it).
- CI run #256 for the candidate was queued at the time of this entry. No result is claimed.
- Earlier successful installer artifacts from `implementation-foundation` (e.g. run #139) are from older commits and are not release artifacts for this candidate.
- No physical Windows 11 hardware acceptance has been performed. No requirement is promoted to DONE based on static source inspection or build compilation alone.

## 2026-12-16 — Release candidate CI correction
- Fixed fullscreen visualizer overlay initialization: the optional now-playing overlay is now initialized from `FullscreenWindow.__init__`, not from the volume OSD builder.
- CI exposed the regression: compile passed; 25 tests passed and the visualizer overlay test failed before this correction.
- Configure the release-candidate branch push to publish the installer artifact after successful install/launch/uninstall checks.
- Awaiting the rerun for the corrected branch head; no installer artifact is claimed until it is produced and verified.
