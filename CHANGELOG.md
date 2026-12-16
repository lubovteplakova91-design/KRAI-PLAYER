# Changelog — repair-bootstrap-20261216

## 2026-12-16 — bootstrap repair and first installer pipeline attempt

Baseline: `KRAI-PLAYER` at `210bdb5230d41a14aa0f49fd4738a2e7c1b3d8e5`.

Changes on this branch:
- Align application imports with the actual root-module layout (`main.py`, `main_window.py`, `engine.py`, `metadata.py`).
- Add pytest to requirements and replace stale smoke assertions with checks for `KraiMainWindow` and the real media classifier.
- Add the six missing named EQ presets so the source contains the 13 presets specified by AUD-060.
- Add the N, P, Ctrl+M and Ctrl+O shortcuts specified by AUD-036 through AUD-039.
- Put the Inno Setup script at `installer/KRAI_Setup.iss`, the path expected by `build_windows.ps1`.
- Change the Windows workflow to run tests, invoke the offline installer builder and upload `release/KRAI_Setup.exe`.
- Bring `KRAI_MASTER_SPECIFICATION.md` into this branch and add a 286-row baseline audit under `docs/`.

Validation:
- GitHub Actions run `49831862328` passed the test step at the time of this note.
- The installer build step was still running when this note was written.
- No successful installer artifact, frozen-app startup test, clean Windows 11 installation, or real audio/video/fullscreen acceptance test has yet been confirmed.

All changes in this branch are candidates until the full workflow and target-machine acceptance checks pass. The default branch has not been changed.
