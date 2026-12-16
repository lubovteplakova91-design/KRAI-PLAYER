# KRAI PLAYER — WORK LOG

## Current state

- Working branch: `krai-release-20261216`
- Current branch head before this work-log update: `556f1a140e87aa0ec815880375cb4b06096ea781`
- Target platform: Windows 11 x64.
- Main branch has not been modified. No force-push or history rewrite used.
- Master specification remains at 286 unique requirement IDs. The tracker rows and IDs are preserved.

## Release / audio status

### Windows Actions #293 — original audio/mute commit

- Tested SHA: `2d2e45331dd61ddad771ccaf8e76c1605440cf61`.
- Compile and pytest steps completed successfully.
- Windows standalone/offline installer build remained `in_progress`; GitHub metadata last updated at 2026-12-16 15:57:48 UTC.
- Job log download returned `BlobNotFound`; artifact list was empty.
- GitHub rejected a job rerun with HTTP 403 because the workflow run still reports `in_progress`.
- There is no available Actions cancellation/dispatch operation in the connected GitHub tool set. Do not claim #293 finished and do not infer installer success.
- A PR-only check on the same SHA (#294) passed, but that workflow condition intentionally skips the installer build on pull_request events.

### CI isolation and current video/visualizer work

- `e9483bae6753011914597d38a801847cb47fe946`: release workflow now has `cancel-in-progress: false`, only watches the release branch/tags, and has a 90-minute job timeout. Independent `.github/workflows/pr-checks.yml` handles pull requests with cancellable quick checks.
- `e9483bae` also introduced generation/path guards for delayed video HWND rebind callbacks, a checked LibVLC bind result with rollback, and tests. First CI exposed a fake-owner setup error: 3 failed, 39 passed.
- `556f1a140e87aa0ec815880375cb4b06096ea781`: repaired fake-owner method bindings; visualizer only animates for active audio, not video; added parameterized regression tests; tracker VIS-012, VID-058, VID-060 updated conservatively.
- Windows build #296 and PR checks #2 both exposed the next fixture omission: `save_current_progress` missing from the fake owner when testing paused states. Result: 2 failed, 45 passed. No installer step ran and no Artifact was published.

## Next actions (must be executed, not assumed)

1. Add `save_current_progress=lambda: None` to the visualizer state test fake owner.
2. Add fail-closed SHA-256 validation to every downloaded build runtime in `build_windows.ps1`: pinned SHA-256 for the Python 3.11.9 installer; VideoLAN's published `.sha256` sidecar for VLC; pinned SHA-256 plus Microsoft Authenticode verification for the versioned VC++ redistributable; Inno Setup's published `.issig` file-hash for its immutable release installer. Validate cached files as well as fresh downloads.
3. Update BLD-018 to PARTIAL (implementation added, Windows build validation pending); do not mark it DONE yet.
4. Commit the PowerShell parser fix, tracker evidence and updated work log; inspect the new Windows Actions and PR check jobs.
5. Repair any failures from actual logs. A successful pytest step is not a successful installer build.
6. Verify standalone EXE, `release/KRAI_Setup.exe`, silent install, ten-second installed app startup, VLC runtime presence, uninstall and empty install directory, then verify the uploaded GitHub Artifact belongs to the exact successful run/commit.
7. Continue the 286-ID audit after the release pipeline: playback queue/position, visualizer WASAPI and frame timing, video HWND/fullscreen/frame output, online provider adapters, shortcuts, UI, and settings. Add regression tests and keep physical Windows 11 acceptance marked unverified where not observed.

## Integrity rules

- Do not change main.
- Do not use force-push.
- Do not declare the product complete without 286/286 acceptance evidence and a tested Windows 11 installer.
- Never mark requirement DONE/VERIFIED based only on source presence, compileall, or fake LibVLC tests.


## Update after build #297 (2026-12-17)

- Commit `01c4ee93967e71e5058e6bd03404fa9a6e204768` fixed the paused-state test fixture and added fail-closed SHA-256 / Authenticode validation for external build runtimes. PR checks #3 passed; Windows build #297 compiled and ran pytest successfully (`47 passed in 1.15s`) but the build script parser rejected `$Path:` in an interpolated error string at line 40. No EXE or Artifact was produced by #297.
- Follow-up commit fixes the variable interpolation as `${Path}:` and makes the Inno Setup .issig regex use a single regex backslash (`\s+`). The next required action is to run the full Windows pipeline, confirm Python/VLC/VC++/Inno SHA validation, and then fix any digest, signer or installer errors from that actual run.
