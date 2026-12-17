# KRAI PLAYER — WORK LOG

## Current state

- Working branch: `krai-release-20261216`
- Current branch head before this work-log update: `556f1a140e87aa0ec815880375cb4b06096ea781`
- Target platform: Windows 11 x64.
- Main branch has not been modified. No force-push or history rewrite used.
- Master specification remains at 286 unique requirement IDs. The tracker rows and IDs are preserved.

## Release / audio status

### Windows Actions #293 — original audio/mute commit

- Run ID: `49839534207`; tested SHA: `2d2e45331dd61ddad771ccaf8e76c1605440cf61`; status: `completed / success`.
- All job steps passed: compile, pytest (`37 passed in 2.53s`), standalone/offline installer build, silent install, 10-second process-start check, VLC runtime presence, silent uninstall and artifact upload.
- Artifact: `KRAI-PLAYER-windows-x64-installer`, ID `17019568888`, size 290128790 bytes, digest `sha256:e95410472088a1da3abf3e0b4fb563dd3c70b4c3409f0b09a802a42661237ac1`, expires 2027-03-16.
- This is evidence for the older SHA only. The runner startup check used `QT_QPA_PLATFORM=offscreen`; it does not verify audible output, Windows endpoint synchronization, actual video frames, fullscreen geometry, or physical Windows 11 acceptance.

### CI isolation and current video/visualizer work

- `e9483bae6753011914597d38a801847cb47fe946`: release workflow now has `cancel-in-progress: false`, only watches the release branch/tags, and has a 90-minute job timeout. Independent `.github/workflows/pr-checks.yml` handles pull requests with cancellable quick checks.
- `e9483bae` also introduced generation/path guards for delayed video HWND rebind callbacks, a checked LibVLC bind result with rollback, and tests. First CI exposed a fake-owner setup error: 3 failed, 39 passed.
- `556f1a140e87aa0ec815880375cb4b06096ea781`: repaired fake-owner method bindings; visualizer only animates for active audio, not video; added parameterized regression tests; tracker VIS-012, VID-058, VID-060 updated conservatively.
- Windows build #296 and PR checks #2 both exposed the next fixture omission: `save_current_progress` missing from the fake owner when testing paused states. Result: 2 failed, 45 passed. No installer step ran and no Artifact was published.

## Next actions (must be executed, not assumed)

1. Add `save_current_progress=lambda: None` to the visualizer state test fake owner.
2. Add fail-closed SHA-256 validation to every downloaded build runtime in `build_windows.ps1`: pinned SHA-256 for the Python 3.11.9 installer; VideoLAN's published `.sha256` sidecar for VLC; pinned SHA-256 plus Microsoft Authenticode verification for the versioned VC++ redistributable; Inno Setup's published `.issig` file-hash for its immutable release installer. Validate cached files as well as fresh downloads.
3. Update BLD-018 to PARTIAL (implementation added, Windows build validation pending); do not mark it DONE yet.
4. Fix the Inno Setup `.issig` SHA-256 matcher using a single-quoted PowerShell regex and add a regression test for the publisher's `file-hash` record (included in the current repair commit).
5. Run the full Windows pipeline again; verify checksum retrieval, downloaded-file SHA-256 and Authenticode validation, installer compilation, install/launch/uninstall, and artifact provenance.
6. Continue the 286-ID audit: queue/position, online source lifecycle and cancellation, series/season/episode catalog, visualizer WASAPI and frame timing, real video HWND/fullscreen frames, shortcuts, UI and settings.
7. Keep every hardware-dependent or unobserved requirement PARTIAL/NOT TESTED; no VERIFIED promotion without its acceptance evidence.

## Integrity rules

- Do not change main.
- Do not use force-push.
- Do not declare the product complete without 286/286 acceptance evidence and a tested Windows 11 installer.
- Never mark requirement DONE/VERIFIED based only on source presence, compileall, or fake LibVLC tests.


## Update after build #297 (2026-12-17)

- Commit `01c4ee93967e71e5058e6bd03404fa9a6e204768` fixed the paused-state test fixture and added fail-closed SHA-256 / Authenticode validation for external build runtimes. PR checks #3 passed; Windows build #297 compiled and ran pytest successfully (`47 passed in 1.15s`) but the build script parser rejected `$Path:` in an interpolated error string at line 40. No EXE or Artifact was produced by #297.
- Follow-up commit fixes the variable interpolation as `${Path}:` and makes the Inno Setup .issig regex use a single regex backslash (`\s+`). The next required action is to run the full Windows pipeline, confirm Python/VLC/VC++/Inno SHA validation, and then fix any digest, signer or installer errors from that actual run.


## Update after Windows build #298 and checksum repair (2026-12-17)

- Audited actual Windows Actions run \`49843617314\` on candidate SHA \`db15050490da0cb84b542b5c8d42c616d9c46d8f\`: compile succeeded and pytest reported \`47 passed in 1.49s\`; build failed during Inno Setup download integrity verification.
- Log failure: \`Publisher checksum file does not contain a SHA-256 value\` for \`innosetup-7.1.1-x64.exe.issig\`. Install/launch/uninstall and artifact upload did not run.
- Source inspection found the \`.issig\` argument used two backslashes before \`s\` in a PowerShell string. The corrected build script now uses a single-quoted pattern with one backslash; a regression test extracts and checks the exact pattern against a sample \`file-hash\` record.
- #293 is independently confirmed successful, but its artifact is tied to older SHA \`2d2e453...\`; it is not the latest candidate.
- The repair itself does not establish product acceptance. The next Windows build must pass before any installer claim for this candidate; real playback and physical Windows 11 behavior remain unverified.


## Update — Video / Music / Fullscreen UI regression work (2026-12-17)

- Branch: audit-repair-20261217; PR #5 remains open and unmerged. No changes to KRAI-PLAYER (base/main).
- Code inspection found that _video_queue_actions_layout was never saved, although the resize handler expected it. This meant queue action buttons did not receive the responsive direction update.
- Code inspection also found first-show timing weakness: both video action layouts were recalculated only in the main-window resize handler, not after QStackedWidget first exposed VideoPage.
- Production fix in krai_player/ui/main_window.py: store the queue action layout; centralize responsive direction updates; schedule nested VideoPage layout activation after first show and page return; force a guarded LibVLC bind to the active surface HWND after the page geometry is applied.
- Structural separation test added to confirm the visualizer/equalizer/music playlist are descendants of MusicPage and not VideoPage. Native video and overlay lifecycle tests remain in tests/test_video_output_lifecycle.py.
- Commit 0e5a93d66697c5592975d7486e63ffc2d9ff91dc: production code plus tests. Its first PR-check run exposed 3 test-fixture omissions (two fake page-switch owners lacked the new scheduling method; the page-builder harness lacked a fake engine). No production runtime failure was reported by those failures.
- Commit 448cdcd858aaf656844ad2e0fe6388ea01d1ecc8: fixed those test harnesses and asserted the post-return layout sync. CI must pass on this exact SHA before claiming automated acceptance.
- Windows 11 physical monitor/frame/Z-order/seek acceptance is not available from offscreen CI. It remains outstanding and will not be marked done based on mocked LibVLC or runner startup.
