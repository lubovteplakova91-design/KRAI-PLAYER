# KRAI PLAYER — VIDEO / MUSIC / FULLSCREEN UI REGRESSION REPORT

**Date:** 2026-12-17  
**Candidate branch:** `audit-repair-20261217`  
**Candidate SHA:** `c5f33ba2694df232a1c74b2dd7c8740da15e9374`  
**PR:** [#5 — open, draft, unmerged](https://github.com/lubovteplakova91-design/KRAI-PLAYER/pull/5)  
**Baseline:** `KRAI-PLAYER` (unchanged)

> This report distinguishes production code changes, offscreen regression evidence, the Windows runner build, and physical Windows 11 acceptance. It does not mark a visual/runtime defect resolved solely because a mocked or offscreen test passed.

## 1. Summary

- Production changes are limited to `krai_player/ui/main_window.py`; no video playback engine, LibVLC decoding, EQ processing or Premium Silver theme rewrite was made.
- Regression coverage is added in `tests/test_video_output_lifecycle.py`.
- Existing fullscreen controller/transport overlay lifecycle is retained and tested; the new page-layout lifecycle forces a current-HWND rebind after Video page restoration.
- Exact candidate PR-check #170, run `50051455070`, succeeded: **154 passed in 4.67s** with `QT_QPA_PLATFORM=offscreen`.
- Exact candidate Windows build #480, run `50051444613`, passed compile and pytest and was still running the standalone EXE/installer build when this report snapshot was written. Install/launch/uninstall and artifact upload had not yet completed.
- Physical Windows 11 frame rendering, actual audio/video output, native HWND Z-order, DPI scaling and visible seek/control interaction remain unverified. A runner/offscreen test cannot substitute for a physical monitor session.

## 2. Defects, causes and changes

### A. Video library/queue action buttons misaligned on first open

**Confirmed source cause:** `KraiMainWindow.resizeEvent` expected `_video_queue_actions_layout`, but `_build_video_page` did not assign the queue action-row layout to that attribute. Consequently the queue row was omitted from the responsive layout update. In addition, both video action-row directions were only recalculated from the main window's resize handler. The first `QStackedWidget` page show does not guarantee a corresponding resize event after its nested layouts acquire their final width. A later tab switch or resize could therefore make the row appear correct without repairing the first-show path.

**Production change:** store `self._video_queue_actions_layout`; centralize both library/queue direction updates in `_sync_video_action_layouts()`; invoke it from resize and from the Video-page layout sync. Add a first-show callback in `KraiMainWindow.showEvent`; use a generation token to discard stale callbacks when leaving the page.

**Regression evidence:** `test_video_page_first_show_syncs_both_action_rows_and_rebinds_current_hwnd` checks both action rows and the first-show sync; `test_video_page_and_music_equalizer_have_disjoint_widget_ownership` builds the page structure and verifies that music widgets are not children of VideoPage.

### B. Music → Video can leave the native surface/LibVLC target in a stale state

**Confirmed lifecycle weakness:** the generic page-return rebind was queued without force. Qt/LibVLC can retain the same numeric HWND while the per-media video output (vout) has been torn down when the page was hidden or a media item was replaced. A non-forced bind can then treat the unchanged integer as sufficient and skip reapplying it to LibVLC.

**Production change:** after first-show, page return and fullscreen exit, activate layouts from the top-level container through VideoPage; expose/update/raise VideoSurface; validate current page and media path; then force a guarded rebind to the current VideoSurface HWND. Existing generation/path guards and the engine's bind rollback remain in place. The video surface is not reparented into a second top-level window.

**Regression evidence:** existing `test_video_music_tab_round_trips_keep_libvlc_on_current_surface_hwnd` exercises repeated page round-trips and fullscreen layouts; the new first-show test asserts the same current HWND is rebound with `force=True`. These are offscreen Qt tests with a fake LibVLC callback, not proof of visible decoded frames.

### C. Music equalizer/visualizer must not survive above Video

**Source inspection:** the music visualizer and ten-band equalizer are created inside MusicPage's content/splitter. The video surface and video library/queue are separate children of VideoPage in the page stack. No deliberate production layout path was found that inserts the EQ into VideoPage.

**Lifecycle risk fixed:** fullscreen visualizer temporarily reparents its widget into its own top-level fullscreen host. A programmatic page switch away from Music could otherwise leave that host outside the page stack. `switch_page` now exits the visualizer fullscreen host before changing to any page other than Music; the normal music container is restored first.

**Regression evidence:** `test_video_page_and_music_equalizer_have_disjoint_widget_ownership` verifies builder-level ownership; `test_switching_to_video_closes_music_visualizer_fullscreen_before_page_change` verifies the fullscreen visualizer is closed before Video is selected. A physical Windows capture is still needed to rule out OS/native-window compositing or Z-order issues that are invisible to the offscreen backend.

### D. Fullscreen lower control panel position, auto-hide and restoration

**Existing production mechanism inspected:** the fullscreen controller positions the separate transport tool window using the controller's global origin and logical-pixel size, updates on move/resize/show/screen change, raises the panel above the native VLC child HWND, reveals it in the bottom mouse hot-zone, and auto-hides it when idle. Owner minimize suspends controller timers and hides the overlay; owner restore repositions and reveals the controls again.

**Change in this candidate:** Video page geometry/HWND restoration now runs through the same post-layout synchronization after leaving fullscreen. The fullscreen controller and its overlay are not rebuilt into a new video parent, and VideoSurface is not reparented.

**Evidence:** existing lifecycle tests cover bottom positioning, auto-hide/reveal, tool-window ownership and repeated owner hide/show restoration. The exact user-visible failure on Windows has not yet been captured, so native Z-order and cursor interaction remain subject to manual acceptance. No physical-Windows root cause is claimed without that reproduction.

## 3. Changed files and commits

| File | Change |
|---|---|
| `krai_player/ui/main_window.py` | Save queue action layout; responsive video action-row helper; first-show/page-return layout sync with generation guard; force current LibVLC HWND rebind after geometry settles; close Music visualizer fullscreen before switching away from Music. |
| `tests/test_video_output_lifecycle.py` | First-show layout/HWND test; Music/Video widget ownership test; visualizer-host teardown test; corrected fixtures for the new sync method. |
| `KRAI_TEST_PLAN.md` | Added MAN-VID-UI-REG-01 with ten required scenarios, acceptance conditions and L2/L3/L4/L5 evidence distinctions. |
| `KRAI_DEVELOPMENT_TRACKER.md` | Added candidate-delta notes mapping the work to the existing 286 IDs; baseline status columns left unchanged. |
| `WORK_LOG.md` | Recorded cause, changes, commit IDs and evidence boundaries. |
| `KRAI_VIDEO_UI_REGRESSION_REPORT.md` | This report. |

Commits:
- `0e5a93d66697c5592975d7486e63ffc2d9ff91dc` — initial production sync and tests.
- `448cdcd858aaf656844ad2e0fe6388ea01d1ecc8` — corrected test fixtures and first-return sync assertion.
- `e9f9692425f366c54b5f603ad30cc4c71f4ad723` — test plan, 286 tracker candidate delta and work log.
- `428e48d162dd03658eba0ab91adb995b292c27ae` — first-show regression assertion.
- `c5f33ba2694df232a1c74b2dd7c8740da15e9374` — close Music visualizer fullscreen before selecting another page.

## 4. Required scenario coverage

| User scenario | Current evidence | Status |
|---|---|---|
| 1. Start → Video | First-show layout test + showEvent scheduling assertion | Offscreen CI pass; hardware pending |
| 2. Start → Music → Video | Video/Music ownership and repeated page-round-trip tests | Offscreen CI pass; hardware pending |
| 3. Video → Music → Video | Existing repeated round-trip test plus forced HWND rebind test | Offscreen CI pass; hardware pending |
| 4. Video → Fullscreen → Music → Video | Existing safe fullscreen exit/page return tests; Music visualizer teardown test | Partial integration evidence; manual sequence pending |
| 5. Fullscreen → Exit → Fullscreen | Existing 20-cycle Qt surface geometry/HWND test | Offscreen CI pass; native display pending |
| 6. Video → library/queue → Video | Structural video-page test and responsive action-row test | Layout contract pass; interactive manual pass pending |
| 7. Episode change → Fullscreen | Existing repeated media replacement/fullscreen tests | Offscreen/fake-LibVLC pass; visible frames pending |
| 8. Minimize/restore | Existing 20-cycle controller/overlay suspend/restore test | Offscreen Qt pass; Windows owned-window behavior pending |
| 9. Repeated Music/Video switching | Existing multi-scenario round-trip loop | Offscreen Qt pass; compact/wide physical DPI pass pending |
| 10. Restart application | Cold-start first-show logic tested at widget lifecycle level | Packaged clean-install/restart plus manual Windows session pending |

## 5. Automated results and build

Latest exact-source PR-check:
- Run: `50051455070` (#170)
- SHA: `c5f33ba2694df232a1c74b2dd7c8740da15e9374`
- Result: success
- Pytest: **154 passed in 4.67s**
- Qt backend: offscreen

Latest exact-source Windows build:
- Run: `50051444613` (#480)
- SHA: `c5f33ba2694df232a1c74b2dd7c8740da15e9374`
- Compile: success
- Pytest: success
- Installer build: in progress at report snapshot
- Install/launch/uninstall: pending
- Artifact upload: pending

The current workflow launches the installed EXE with `QT_QPA_PLATFORM=offscreen` for its startup smoke check. Even after the runner-local installer workflow succeeds, this proves packaging/startup/uninstall on a hosted runner, not visible video frames, full-screen monitor Z-order, actual audio, seeking with a physical pointer, or Windows DPI correctness.

## 6. 286-requirement tracking

The original 286 IDs remain the single source of truth. This delta is linked to:
- `PRJ-006`, `PRJ-009`
- `UI-011`, `UI-014`, `UI-015`, `UI-016`
- `VID-049`–`VID-061`, `VID-063`

The baseline tracker statuses were not promoted based on these tests. The current candidate has stronger implementation and L2 evidence, but physical Windows acceptance is still outstanding.

## 7. Outstanding physical Windows 11 acceptance

On the target Windows 11 x64 machine, with an actual moving video file:
1. Run every scenario 1–10 from MAN-VID-UI-REG-01 without using a corrective tab switch to make the layout settle.
2. Capture the actual VideoPage first show, VideoSurface HWND, fullscreen bottom panel, cursor reveal/hide, seek and playback buttons.
3. Repeat at the target display scaling and all relevant monitor configurations.
4. Inspect logs for main HWND, VideoSurface HWND, LibVLC-bound HWND, parent/page rectangles, DPR/DPI and vout state.
5. Confirm actual visible moving frames, not just `has_vout` or HWND equality.
6. Install, launch, restart and uninstall the exact installer artifact produced from the accepted SHA.

Until those steps are evidenced on physical Windows 11, the related IDs remain PARTIAL/UNVERIFIED. No claim of complete acceptance is made.
